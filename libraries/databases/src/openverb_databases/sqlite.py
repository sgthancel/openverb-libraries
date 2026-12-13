"""Read-only SQLite actions through the Python OpenVerb executor."""

from base64 import b64encode
from contextlib import closing
import json
from math import isfinite
from pathlib import Path
import sqlite3
from time import monotonic

from openverb import create_executor, load_library

from . import load_manifest


RESULT_BYTES = 1_000_000
QUERY_SECONDS = 2
SQL_BYTES = 32_768
READ_FUNCTIONS = frozenset("""
    abs avg char coalesce concat concat_ws count cume_dist date datetime dense_rank
    first_value format glob group_concat hex ifnull iif instr json json_array
    json_array_length json_extract json_group_array json_group_object json_object
    json_quote json_type json_valid julianday lag last_value lead length like lower
    ltrim max min nth_value ntile nullif octet_length percent_rank printf quote rank
    replace round row_number rtrim sign strftime substr substring sum time timediff
    total trim typeof unicode unixepoch upper
""".split()) | {"->", "->>"}


def _authorize(action, _arg, function, database, _source):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and database in ("main", None):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and function in READ_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _parameter(value):
    return (
        value is None or type(value) in (str, bool)
        or type(value) is int and -(1 << 63) <= value < 1 << 63
        or type(value) is float and isfinite(value)
    )


def _cell(value):
    if isinstance(value, bytes):
        return {"type": "blob", "base64": b64encode(value).decode("ascii")}
    if isinstance(value, float) and not isfinite(value):
        raise ValueError("query returned a non-finite value")
    return value


class SQLiteSession:
    """Read one host-selected database without opening any write connection."""

    def __init__(self, source):
        self._uri = Path(source).resolve().as_uri() + "?mode=ro"
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "schema.inspect": self._schema,
            "table.describe": self._describe,
            "query.execute": self._query,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _connect(self):
        connection = sqlite3.connect(self._uri, uri=True, timeout=1)
        try:
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA trusted_schema = OFF")
            deadline = monotonic() + QUERY_SECONDS
            connection.set_progress_handler(lambda: monotonic() >= deadline, 1000)
            return connection
        except Exception:
            connection.close()
            raise

    def _schema(self):
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT name, type FROM main.sqlite_schema "
                "WHERE type IN ('table', 'view') AND lower(substr(name, 1, 7)) <> 'sqlite_' "
                "ORDER BY name"
            )
            return {"tables": [{"name": name, "type": kind} for name, kind in rows]}

    def _describe(self, name):
        if not isinstance(name, str) or not name:
            raise ValueError("expected a table or view name")
        with closing(self._connect()) as connection:
            found = connection.execute(
                "SELECT name FROM main.sqlite_schema "
                "WHERE name = ? COLLATE NOCASE AND type IN ('table', 'view')",
                (name,),
            ).fetchone()
            if found is None:
                raise ValueError("selected table or view was not found")
            columns = connection.execute(
                'SELECT name, type, "notnull", pk FROM pragma_table_xinfo(?, \'main\') '
                "WHERE hidden <> 1 ORDER BY cid", (found[0],),
            )
            return {"name": found[0], "columns": [
                {"name": column, "declared_type": kind, "not_null": bool(required), "primary_key_position": pk}
                for column, kind, required, pk in columns
            ]}

    def _query(self, sql, parameters=None, limit=100):
        if not isinstance(sql, str) or not sql.strip() or len(sql.encode("utf-8")) > SQL_BYTES:
            raise ValueError("expected a nonempty SQL statement of at most 32768 bytes")
        if parameters is None:
            parameters = []
        if not isinstance(parameters, list) or not all(_parameter(value) for value in parameters):
            raise ValueError("parameters must be an array of SQLite-compatible scalar values")
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be a whole number from 1 to 1000")
        with closing(self._connect()) as connection:
            connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, RESULT_BYTES)
            connection.set_authorizer(_authorize)
            cursor = connection.execute(sql, parameters)
            if cursor.description is None:
                raise ValueError("expected a query that returns rows")
            columns = [column[0] for column in cursor.description]
            used = len(json.dumps(columns).encode("utf-8"))
            rows = []
            truncated = False
            for record in cursor:
                if len(rows) == limit:
                    truncated = True
                    break
                row = [_cell(value) for value in record]
                used += len(json.dumps(row, allow_nan=False).encode("utf-8"))
                if used > RESULT_BYTES:
                    truncated = True
                    break
                rows.append(row)
            return {"columns": columns, "rows": rows, "truncated": truncated}
