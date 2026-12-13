"""Verify read-only SQLite actions against a disposable database."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from openverb_databases import load_manifest
from openverb_databases.sqlite import SQLiteSession


def main():
    with TemporaryDirectory() as directory:
        source = Path(directory) / "project review #1.sqlite"
        with closing(sqlite3.connect(source)) as connection:
            connection.executescript("""
                CREATE TABLE projects (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, hours REAL, attachment BLOB
                );
                CREATE VIEW review AS SELECT id, name, hours, attachment FROM projects;
            """)
            connection.executemany("INSERT INTO projects VALUES (?, ?, ?, ?)", [
                (1, "Bridge", 4.5, b"ok"),
                (2, "Rail", None, None),
                (3, "Survey", 9.0, None),
            ])
            connection.commit()
        before = source.read_bytes()
        session = SQLiteSession(source)
        manifest = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
        covered = set()

        def run(verb, **params):
            return session.execute({"verb": verb, "params": params})

        def check(verb, expected, **params):
            result = run(verb, **params)
            assert result == {"verb": verb, "status": "success", "data": expected}, result
            assert set(expected) == manifest[verb]
            covered.add(verb)

        check("schema.inspect", {"tables": [
            {"name": "projects", "type": "table"}, {"name": "review", "type": "view"},
        ]})
        check("table.describe", {"name": "projects", "columns": [
            {"name": "id", "declared_type": "INTEGER", "not_null": False, "primary_key_position": 1},
            {"name": "name", "declared_type": "TEXT", "not_null": True, "primary_key_position": 0},
            {"name": "hours", "declared_type": "REAL", "not_null": False, "primary_key_position": 0},
            {"name": "attachment", "declared_type": "BLOB", "not_null": False, "primary_key_position": 0},
        ]}, name="PROJECTS")
        check("query.execute", {
            "columns": ["id", "name", "hours", "attachment"],
            "rows": [[1, "Bridge", 4.5, {"type": "blob", "base64": "b2s="}], [2, "Rail", None, None]],
            "truncated": True,
        }, sql="SELECT id, name, hours, attachment FROM review WHERE id >= ? ORDER BY id",
           parameters=[1], limit=2)
        check("query.execute", {"columns": ["name"], "rows": [], "truncated": False},
              sql="SELECT name FROM projects WHERE name = ?", parameters=["' OR 1=1 --"])
        check("query.execute", {"columns": ["total"], "rows": [[3]], "truncated": False},
              sql="SELECT count(*) AS total FROM projects")
        large_value = "x" * 510_000
        limited = run("query.execute", sql="SELECT ? AS value UNION ALL SELECT ?",
                      parameters=[large_value, large_value])
        assert limited == {"verb": "query.execute", "status": "success", "data": {
            "columns": ["value"], "rows": [[large_value]], "truncated": True,
        }}
        slow = run("query.execute", sql=(
            "WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n + 1 FROM seq) "
            "SELECT sum(n) FROM seq"
        ))
        assert slow["status"] == "error" and "interrupted" in slow["error_message"], slow
        for sql in (
            "UPDATE projects SET name = 'changed'",
            "ATTACH DATABASE ':memory:' AS other",
            "PRAGMA query_only = OFF",
            "SELECT load_extension('disabled')",
            "SELECT 1; SELECT 2",
        ):
            assert run("query.execute", sql=sql)["status"] == "error", sql
        assert run("query.execute", sql="SELECT ?", parameters=[float("inf")])["status"] == "error"
        assert run("table.describe", name="missing")["status"] == "error"
        assert run("database.write")["status"] == "error"
        assert source.read_bytes() == before
        assert covered == set(manifest)
        print("Verified SQLite schema, typed rows, bound parameters, limits, and read-only enforcement.")


if __name__ == "__main__":
    main()
