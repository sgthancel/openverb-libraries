"""Apply ordered, explicit transformations to a host-selected delimited dataset."""

import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from os import link, name
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from openverb import create_executor, load_library

from . import load_manifest


INTEGER = re.compile(r"[+-]?[0-9]+")
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
MODES = {"trim", "lower", "upper", "casefold", "collapse_whitespace", "integer", "decimal", "boolean", "date"}


def require_fields(operation, required, optional=()):
    if not required <= operation.keys() or operation.keys() - required - set(optional):
        raise ValueError(f"Invalid fields for operation {operation.get('op')!r}.")


def columns_for(value, columns):
    if not isinstance(value, list) or not value or any(not isinstance(item, str) or item not in columns for item in value):
        raise ValueError("Select one or more existing columns.")
    if len(set(value)) != len(value):
        raise ValueError("Column selections must be unique.")
    return value


def normalize(value, mode, date_format):
    if mode == "trim":
        return value.strip()
    if mode == "lower":
        return value.lower()
    if mode == "upper":
        return value.upper()
    if mode == "casefold":
        return value.casefold()
    if mode == "collapse_whitespace":
        return " ".join(value.split())

    value = value.strip()
    if not value:
        return ""
    if mode == "integer":
        if not INTEGER.fullmatch(value):
            raise ValueError("Expected an integer.")
        digits = value.lstrip("+-").lstrip("0") or "0"
        return "-" + digits if value.startswith("-") and digits != "0" else digits
    if mode == "decimal":
        if not DECIMAL.fullmatch(value):
            raise ValueError("Expected a finite decimal.")
        try:
            number = Decimal(value)
            if not number.is_finite():
                raise ValueError("Expected a finite decimal.")
            if number.is_zero():
                return "0"
            sign, digits, exponent = number.as_tuple()
            last = len(digits)
            while last > 1 and digits[last - 1] == 0:
                last -= 1
            return str(Decimal((sign, digits[:last], exponent + len(digits) - last)))
        except InvalidOperation as exc:
            raise ValueError("Invalid decimal.") from exc
    if mode == "boolean":
        if value.casefold() in ("true", "yes", "1"):
            return "true"
        if value.casefold() in ("false", "no", "0"):
            return "false"
        raise ValueError("Expected a boolean.")
    if date_format is not None:
        return datetime.strptime(value, date_format).date().isoformat()
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Expected an ISO date.")
    return parsed.isoformat()


def matches(value, operator, expected):
    if operator == "equals":
        return value == expected
    if operator == "not_equals":
        return value != expected
    if operator == "contains":
        return expected in value
    if operator == "starts_with":
        return value.startswith(expected)
    if operator == "is_blank":
        return not value.strip()
    return bool(value.strip())


class DataTransformSession:
    """Preview and export explicit transformations of an immutable source snapshot."""

    def __init__(self, source, destination=None, *, delimiter=","):
        if delimiter not in (",", "\t", ";", "|"):
            raise ValueError("Choose comma, tab, semicolon, or pipe.")
        self._destination = Path(destination).absolute() if destination is not None else None
        if self._destination is not None and self._destination.suffix.lower() not in (".csv", ".tsv"):
            raise ValueError("Choose a CSV or TSV output path.")
        with Path(source).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            header = next(reader, None)
            if not header or any(not column.strip() for column in header) or len(set(header)) != len(header):
                raise ValueError("Expected unique, nonempty column names.")
            self._columns = header
            self._rows = []
            for number, row in enumerate(reader, 1):
                if len(row) != len(header):
                    raise ValueError(f"Incorrect width in record {number}.")
                self._rows.append(dict(zip(header, row)))
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "data.transform_preview": self._preview,
            "data.transform_export": self._export,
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

    def _apply(self, operations):
        if not isinstance(operations, list):
            raise ValueError("Provide an ordered list of operations.")
        columns = list(self._columns)
        rows = [row.copy() for row in self._rows]
        steps = []
        for operation in operations:
            if not isinstance(operation, dict) or not isinstance(operation.get("op"), str):
                raise ValueError("Each operation needs an op name.")
            op = operation["op"]
            before_rows, before_columns = len(rows), len(columns)
            if op == "select":
                require_fields(operation, {"op", "columns"})
                columns = columns_for(operation["columns"], columns).copy()
                rows = [{column: row[column] for column in columns} for row in rows]
            elif op == "rename":
                require_fields(operation, {"op", "mapping"})
                mapping = operation["mapping"]
                if not isinstance(mapping, dict) or not mapping or any(
                    key not in columns or not isinstance(value, str) or not value.strip()
                    for key, value in mapping.items()
                ):
                    raise ValueError("Expected existing columns mapped to nonempty names.")
                renamed = [mapping.get(column, column) for column in columns]
                if len(set(renamed)) != len(renamed):
                    raise ValueError("Renamed columns collide.")
                rows = [{mapping.get(column, column): row[column] for column in columns} for row in rows]
                columns = renamed
            elif op == "normalize":
                require_fields(operation, {"op", "columns", "mode"}, {"format"})
                selected = columns_for(operation["columns"], columns)
                mode = operation["mode"]
                date_format = operation.get("format")
                if not isinstance(mode, str) or mode not in MODES:
                    raise ValueError("Unknown normalization mode.")
                if "format" in operation and (mode != "date" or not isinstance(date_format, str) or not date_format):
                    raise ValueError("A date format is only valid for date normalization.")
                for number, row in enumerate(rows, 1):
                    for column in selected:
                        try:
                            row[column] = normalize(row[column], mode, date_format)
                        except (ValueError, OverflowError) as exc:
                            raise ValueError(f"Cannot normalize record {number}, column {column}.") from exc
            elif op == "replace":
                require_fields(operation, {"op", "columns", "values"})
                selected = columns_for(operation["columns"], columns)
                mapping = operation["values"]
                if not isinstance(mapping, dict) or any(not isinstance(key, str) or not isinstance(value, str)
                                                         for key, value in mapping.items()):
                    raise ValueError("Replacement values must map strings to strings.")
                for row in rows:
                    for column in selected:
                        row[column] = mapping.get(row[column], row[column])
            elif op == "filter":
                operator = operation.get("operator")
                if not isinstance(operator, str) or operator not in {
                    "equals", "not_equals", "contains", "starts_with", "is_blank", "not_blank"
                }:
                    raise ValueError("Unknown filter operator.")
                blank = operator in ("is_blank", "not_blank")
                required = {"op", "column", "operator"}
                require_fields(operation, required if blank else required | {"value"})
                column = operation["column"]
                expected = operation.get("value")
                if not isinstance(column, str) or column not in columns or (not blank and not isinstance(expected, str)):
                    raise ValueError("Invalid filter column or value.")
                rows = [row for row in rows if matches(row[column], operator, expected)]
            elif op == "deduplicate":
                require_fields(operation, {"op", "columns"})
                selected = columns_for(operation["columns"], columns)
                seen = set()
                unique = []
                for row in rows:
                    key = tuple(row[column] for column in selected)
                    if key not in seen:
                        seen.add(key)
                        unique.append(row)
                rows = unique
            elif op == "sort":
                require_fields(operation, {"op", "columns", "descending"})
                selected = columns_for(operation["columns"], columns)
                if type(operation["descending"]) is not bool:
                    raise ValueError("Descending must be a boolean.")
                rows.sort(key=lambda row: tuple(row[column] for column in selected), reverse=operation["descending"])
            else:
                raise ValueError(f"Unknown transformation operation: {op}")
            steps.append({"op": op, "before_rows": before_rows, "after_rows": len(rows),
                          "before_columns": before_columns, "after_columns": len(columns)})
        return columns, rows, steps

    def _preview(self, operations, limit=20):
        if type(limit) is not int or not 0 <= limit <= 100:
            raise ValueError("Preview limit must be an integer between 0 and 100.")
        columns, rows, steps = self._apply(operations)
        return {"columns": columns, "row_count": len(rows), "steps": steps,
                "rows": [[row[column] for column in columns] for row in rows[:limit]],
                "truncated": len(rows) > limit}

    def _export(self, operations):
        if self._destination is None:
            raise ValueError("The host must select a CSV or TSV output path.")
        columns, rows, steps = self._apply(operations)
        delimiter = "\t" if self._destination.suffix.lower() == ".tsv" else ","
        with NamedTemporaryFile(dir=self._destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with temporary.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream, delimiter=delimiter)
                writer.writerow(columns)
                writer.writerows([row[column] for column in columns] for row in rows)
            if name == "nt":
                temporary.rename(self._destination)
            else:
                link(temporary, self._destination)
        finally:
            temporary.unlink(missing_ok=True)
        return {"columns": columns, "row_count": len(rows), "steps": steps, "output": self._destination.name}
