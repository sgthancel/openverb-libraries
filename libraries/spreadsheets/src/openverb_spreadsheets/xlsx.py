"""Run OpenVerb spreadsheet actions against a host-selected workbook."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, time, timedelta
from hashlib import sha256
from io import BytesIO
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4

from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, MergedCell
from openpyxl.utils.cell import range_boundaries
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula
from openverb import create_executor, load_library

from .manifest import load_manifest


APPLY = "sheet.apply_update"
MAX_CELLS = 10_000


@dataclass
class Preview:
    workbook_hash: str
    sheet: str
    edits: tuple


@contextmanager
def workbook_from(content):
    workbook = load_workbook(BytesIO(content))
    try:
        yield workbook
    finally:
        workbook.close()


def wire_value(value):
    if isinstance(value, ArrayFormula):
        return value.text
    if isinstance(value, DataTableFormula):
        return {"formula_type": "data_table", "attributes": dict(value)}
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    return value


def rectangle(reference):
    if not isinstance(reference, str):
        raise ValueError("range must be an A1 address or rectangle")
    left, top, right, bottom = range_boundaries(reference)
    if None in (left, top, right, bottom):
        raise ValueError("use a bounded A1 range such as A1:B3")
    if not (1 <= left <= right <= 16_384 and 1 <= top <= bottom <= 1_048_576):
        raise ValueError("range is outside Excel worksheet bounds or reversed")
    if (right - left + 1) * (bottom - top + 1) > MAX_CELLS:
        raise ValueError(f"range exceeds {MAX_CELLS} cells")
    return left, top, right, bottom


def validate_value(value):
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, str) and value and len(value) <= 32767:
        if not ILLEGAL_CHARACTERS_RE.search(value):
            return
    if isinstance(value, int) and abs(value) <= 999_999_999_999_999:
        return
    if isinstance(value, float) and math.isfinite(value):
        return
    raise ValueError("expected null, a valid nonempty cell string, a boolean, or an Excel number")


def describe_edits(edits):
    return [
        {"cell": address, "before": wire_value(before), "after": after}
        for address, before, after in edits
    ]


class WorkbookSession:
    """Bind actions to paths picked by the host and require host approval for writes."""

    def __init__(self, source, destination):
        self._source = Path(source).resolve()
        self._destination = Path(destination).resolve()
        if self._source.suffix.lower() != ".xlsx" or self._destination.suffix.lower() != ".xlsx":
            raise ValueError("source and destination must be .xlsx files")
        if self._source == self._destination:
            raise ValueError("choose a separate output path")

        self._lock = Lock()
        self._previews = {}
        self._executor = create_executor(load_library(load_manifest()))
        handlers = {
            "workbook.list_sheets": self._list_sheets,
            "sheet.read_range": self._read_range,
            "sheet.preview_update": self._preview_update,
            APPLY: self._apply_update,
        }
        for verb, handler in handlers.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @staticmethod
    def _wrap(verb, handler):
        def run(params):
            return {"verb": verb, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action, *, approved_preview_id=None):
        """Supply approved_preview_id from trusted host code after review."""
        verb = action.get("verb")
        params = action.get("params", {})
        if not isinstance(verb, str) or not isinstance(params, dict):
            return {"verb": None, "status": "error", "error_message": "invalid action"}

        with self._lock:
            if verb == APPLY:
                preview_id = params.get("preview_id")
                if not isinstance(preview_id, str) or preview_id not in self._previews:
                    return {"verb": verb, "status": "error", "error_message": "unknown preview"}
                if preview_id != approved_preview_id:
                    return {"verb": verb, "status": "needs_confirmation", "data": {
                        "preview_id": preview_id,
                    }}
            return self._executor.execute(action)

    def _list_sheets(self):
        with workbook_from(self._source.read_bytes()) as workbook:
            return {"sheets": [sheet.title for sheet in workbook.worksheets]}

    def _read_range(self, sheet, range):
        left, top, right, bottom = rectangle(range)
        with workbook_from(self._source.read_bytes()) as workbook:
            rows = workbook[sheet].iter_rows(
                min_row=top, max_row=bottom, min_col=left, max_col=right, values_only=True
            )
            return {"sheet": sheet, "range": range,
                    "values": [[wire_value(cell) for cell in row] for row in rows]}

    def _preview_update(self, sheet, range, values):
        left, top, right, bottom = rectangle(range)
        width, height = right - left + 1, bottom - top + 1
        if not isinstance(values, list) or len(values) != height:
            raise ValueError("values must match the range height")
        content = self._source.read_bytes()
        edits = []
        with workbook_from(content) as workbook:
            worksheet = workbook[sheet]

            for row_number, values_row in enumerate(values, start=top):
                if not isinstance(values_row, list) or len(values_row) != width:
                    raise ValueError("values must match the range width")
                for column, value in enumerate(values_row, start=left):
                    validate_value(value)
                    cell = worksheet.cell(row_number, column)
                    if isinstance(cell, MergedCell):
                        raise ValueError(f"cannot update merged cell {cell.coordinate}")
                    if cell.value != value or type(cell.value) is not type(value) or cell.data_type == "f":
                        edits.append((cell.coordinate, cell.value, value))

        preview_id = uuid4().hex
        self._previews[preview_id] = Preview(sha256(content).hexdigest(), sheet, tuple(edits))
        return {"preview_id": preview_id, "sheet": sheet, "changes": describe_edits(edits)}

    def _apply_update(self, preview_id):
        preview = self._previews[preview_id]
        content = self._source.read_bytes()
        if sha256(content).hexdigest() != preview.workbook_hash:
            raise ValueError("source has changed since preview; create a new preview")

        with workbook_from(content) as workbook:
            worksheet = workbook[preview.sheet]
            for address, _, value in preview.edits:
                cell = worksheet[address]
                cell.value = value
                if isinstance(value, str):
                    cell.data_type = "s"

            with NamedTemporaryFile(dir=self._destination.parent, suffix=".xlsx", delete=False) as temp:
                temporary = Path(temp.name)
            try:
                workbook.save(temporary)
                # Publish the complete file atomically and fail if the output already exists.
                if os.name == "nt":
                    # Windows rename fails if the destination already exists.
                    temporary.rename(self._destination)
                else:
                    self._destination.hardlink_to(temporary)
            finally:
                temporary.unlink(missing_ok=True)

        del self._previews[preview_id]
        return {
            "preview_id": preview_id,
            "output": self._destination.name,
            "sheet": preview.sheet,
            "changes": describe_edits(preview.edits),
        }
