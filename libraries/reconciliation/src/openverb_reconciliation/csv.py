"""Reconcile two host-selected delimited datasets using exact composite keys."""

import csv
import json
from os import link, name
from pathlib import Path
from tempfile import NamedTemporaryFile

from openverb import create_executor, load_library

from . import load_manifest


def read_table(path, delimiter):
    if delimiter not in (",", "\t", ";", "|"):
        raise ValueError("Choose comma, tab, semicolon, or pipe.")
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        header = next(reader, None)
        if not header or any(not column.strip() for column in header) or len(set(header)) != len(header):
            raise ValueError("Expected unique, nonempty column names.")
        rows = []
        for number, values in enumerate(reader, 1):
            if len(values) != len(header):
                raise ValueError(f"Incorrect width in record {number}.")
            rows.append(dict(zip(header, values)))
    return header, rows


def validate_mapping(mapping, left_header, right_header, *, required):
    if not isinstance(mapping, dict) or (required and not mapping):
        raise ValueError("Expected a column mapping.")
    if any(left not in left_header or not isinstance(right, str) or right not in right_header
           for left, right in mapping.items()):
        raise ValueError("Unknown mapped column.")
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("Right columns must be unique.")


def index_rows(rows, columns):
    groups = {}
    missing = []
    for number, row in enumerate(rows, 1):
        key = tuple(row[column] for column in columns)
        if any(not value.strip() for value in key):
            missing.append(number)
        else:
            groups.setdefault(key, []).append(number)
    return groups, missing


class ReconciliationSession:
    """Compare immutable snapshots of two independently selected datasets."""

    def __init__(self, left, right, destination=None, *, left_delimiter=",", right_delimiter=","):
        self._left_header, self._left = read_table(left, left_delimiter)
        self._right_header, self._right = read_table(right, right_delimiter)
        self._destination = Path(destination).absolute() if destination is not None else None
        if self._destination is not None and self._destination.suffix.lower() != ".json":
            raise ValueError("Choose a JSON output path.")
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "reconciliation.compare": self._compare,
            "reconciliation.export": self._export,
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

    def _compare(self, keys, fields):
        validate_mapping(keys, self._left_header, self._right_header, required=True)
        validate_mapping(fields, self._left_header, self._right_header, required=False)
        left, left_missing = index_rows(self._left, keys)
        right, right_missing = index_rows(self._right, keys.values())
        counts = dict.fromkeys(("matched", "different", "left_only", "right_only", "ambiguous", "missing_key"), 0)
        records = []

        def record(status, key, left_rows, right_rows, differences):
            counts[status] += 1
            records.append({"status": status, "key": key, "left_rows": left_rows,
                            "right_rows": right_rows, "differences": differences})

        for key in dict.fromkeys([*left, *right]):
            left_rows = left.get(key, [])
            right_rows = right.get(key, [])
            differences = []
            if len(left_rows) > 1 or len(right_rows) > 1:
                status = "ambiguous"
            elif not right_rows:
                status = "left_only"
            elif not left_rows:
                status = "right_only"
            else:
                a = self._left[left_rows[0] - 1]
                b = self._right[right_rows[0] - 1]
                differences = [
                    {"left_column": x, "right_column": y, "left_value": a[x], "right_value": b[y]}
                    for x, y in fields.items() if a[x] != b[y]
                ]
                status = "different" if differences else "matched"
            record(status, dict(zip(keys, key)), left_rows, right_rows, differences)
        for number in left_missing:
            record("missing_key", None, [number], [], [])
        for number in right_missing:
            record("missing_key", None, [], [number], [])
        return {"counts": counts, "records": records}

    def _export(self, keys, fields):
        if self._destination is None:
            raise ValueError("The host must choose a JSON output path.")
        report = self._compare(keys, fields)
        with NamedTemporaryFile(dir=self._destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            if name == "nt":
                temporary.rename(self._destination)
            else:
                link(temporary, self._destination)
        finally:
            temporary.unlink(missing_ok=True)
        return {"output": self._destination.name, "counts": report["counts"]}
