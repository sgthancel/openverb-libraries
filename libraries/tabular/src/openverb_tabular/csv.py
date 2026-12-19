"""Inspect and validate a host-selected CSV or TSV snapshot."""

import csv
from datetime import date
from decimal import Decimal, InvalidOperation
from io import StringIO
import json
from os import link, name
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from openverb import create_executor, load_library

from . import load_manifest


TYPES = {"string", "integer", "number", "boolean", "date"}
INTEGER = re.compile(r"[+-]?[0-9]+")
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def matches(value, kind):
    if kind == "string":
        return True
    if kind == "integer":
        return INTEGER.fullmatch(value) is not None
    if kind == "number":
        try:
            return NUMBER.fullmatch(value) is not None and Decimal(value).is_finite()
        except InvalidOperation:
            return False
    if kind == "boolean":
        return value.lower() in ("true", "false")
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def csv_text(header, rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue()


class TabularSession:
    """Profile and validate an immutable, in-memory delimited-file snapshot."""

    def __init__(self, source, destination=None, *, delimiter=","):
        if delimiter not in (",", "\t", ";", "|"):
            raise ValueError("Choose comma, tab, semicolon, or pipe as the delimiter.")
        self._destination = Path(destination).absolute() if destination is not None else None
        if self._destination is not None and self._destination.suffix.lower() != ".zip":
            raise ValueError("Choose a ZIP output path.")
        with Path(source).open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            self._header = next(reader, None)
            if not self._header or any(not column.strip() for column in self._header):
                raise ValueError("Expected a header with nonempty column names.")
            if len(set(self._header)) != len(self._header):
                raise ValueError("Column names must be unique.")
            self._rows = list(reader)
        self._indices = {column: index for index, column in enumerate(self._header)}
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "table.profile": self._profile,
            "table.validate": self._validate,
            "table.export_validated": self._export,
        }.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @staticmethod
    def _wrap(verb, handler):
        def run(params):
            return {"verb": verb, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _profile(self):
        valid = [row for row in self._rows if len(row) == len(self._header)]
        columns = []
        for index, column in enumerate(self._header):
            values = [row[index] for row in valid if row[index].strip()]
            distinct = set(values)
            candidates = sorted(kind for kind in TYPES if values and all(matches(value, kind) for value in distinct))
            columns.append({"name": column, "nonempty_count": len(values), "blank_count": len(valid) - len(values),
                            "distinct_count": len(distinct), "matching_types": candidates})
        return {"columns": columns, "row_count": len(self._rows), "malformed_count": len(self._rows) - len(valid)}

    def _rules(self, schema):
        if not isinstance(schema, dict) or not schema:
            raise ValueError("Provide at least one column rule.")
        rules = []
        for column, rule in schema.items():
            if column not in self._indices:
                raise ValueError(f"Unknown column: {column}")
            if not isinstance(rule, dict) or set(rule) != {"type", "required"}:
                raise ValueError(f"Column {column} requires type and required.")
            if not isinstance(rule["type"], str) or rule["type"] not in TYPES or type(rule["required"]) is not bool:
                raise ValueError(f"Invalid rule for column {column}.")
            rules.append((column, self._indices[column], rule["type"], rule["required"]))
        return rules

    def _partition(self, schema):
        rules = self._rules(schema)
        accepted = []
        rejected = []
        for number, row in enumerate(self._rows, 1):
            issues = []
            if len(row) != len(self._header):
                issues.append({"column": None, "code": "row_width"})
            else:
                for column, index, kind, required in rules:
                    value = row[index]
                    if not value.strip():
                        if required:
                            issues.append({"column": column, "code": "required"})
                    elif not matches(value, kind):
                        issues.append({"column": column, "code": "type"})
            if issues:
                rejected.append({"row_number": number, "issues": issues, "values": row})
            else:
                accepted.append(row)
        return accepted, rejected

    def _validate(self, schema):
        accepted, rejected = self._partition(schema)
        return {"row_count": len(self._rows), "accepted_count": len(accepted), "rejected_count": len(rejected),
                "issues": [{"row_number": row["row_number"], "issues": row["issues"]} for row in rejected[:100]],
                "issues_truncated": len(rejected) > 100}

    def _export(self, schema):
        if self._destination is None:
            raise ValueError("The host must select a ZIP output path.")
        accepted, rejected = self._partition(schema)
        with NamedTemporaryFile(dir=self._destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
                archive.writestr("accepted.csv", csv_text(self._header, accepted))
                archive.writestr("rejected.csv", csv_text(
                    ["row_number", "issues_json", "values_json"],
                    ((row["row_number"], json.dumps(row["issues"], ensure_ascii=False),
                      json.dumps(row["values"], ensure_ascii=False)) for row in rejected),
                ))
            if name == "nt":
                temporary.rename(self._destination)
            else:
                link(temporary, self._destination)
        finally:
            temporary.unlink(missing_ok=True)
        return {"output": self._destination.name, "accepted_count": len(accepted), "rejected_count": len(rejected)}
