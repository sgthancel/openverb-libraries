"""Verify the installed transform package against an actual delimited dataset."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_data_transform import load_manifest
from openverb_data_transform.csv import DataTransformSession


def main():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "source.csv"
        output = root / "transformed.tsv"
        with source.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerows([
                [" ID ", "Name", "Amount", "Active", "Date", "Group", "Note"],
                ["001", "  Alice  Smith ", "12.500", "YES", "12/31/2025", "legacy", "two\nlines"],
                ["001", "Alice duplicate", "99.00", "true", "12/31/2025", "legacy", "duplicate"],
                ["002", "Bob", "-0.00", "no", "01/01/2026", "new", "filtered"],
                ["003", " C\u00c9LINE ", "1e3", "1", "02/28/2026", "current", "retained"],
                ["004", "  ", "", "true", "03/01/2026", "current", "blank"],
            ])
        original = source.read_bytes()
        session = DataTransformSession(source, output)
        operations = [
            {"op": "rename", "mapping": {" ID ": "id", "Name": "name", "Amount": "amount"}},
            {"op": "normalize", "columns": ["name"], "mode": "collapse_whitespace"},
            {"op": "normalize", "columns": ["name"], "mode": "casefold"},
            {"op": "normalize", "columns": ["amount"], "mode": "decimal"},
            {"op": "normalize", "columns": ["Active"], "mode": "boolean"},
            {"op": "normalize", "columns": ["Date"], "mode": "date", "format": "%m/%d/%Y"},
            {"op": "replace", "columns": ["Group"], "values": {"legacy": "current"}},
            {"op": "filter", "column": "Active", "operator": "equals", "value": "true"},
            {"op": "filter", "column": "name", "operator": "not_blank"},
            {"op": "deduplicate", "columns": ["id", "Group"]},
            {"op": "select", "columns": ["id", "name", "amount", "Date", "Note"]},
            {"op": "sort", "columns": ["name"], "descending": False},
        ]
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        preview = execute("data.transform_preview", operations=operations, limit=1)
        assert preview["columns"] == ["id", "name", "amount", "Date", "Note"]
        assert preview["row_count"] == 2 and preview["truncated"]
        assert preview["rows"] == [["001", "alice smith", "12.5", "2025-12-31", "two\nlines"]]
        assert preview["steps"][7]["after_rows"] == 4
        assert preview["steps"][8]["after_rows"] == 3
        assert preview["steps"][9]["after_rows"] == 2
        assert preview["steps"][10]["after_columns"] == 5
        assert execute("data.transform_preview", operations=operations)["rows"][1] == [
            "003", "c\u00e9line", "1E+3", "2026-02-28", "retained",
        ]
        assert execute("data.transform_preview", operations=[], limit=0)["row_count"] == 5
        integers = execute("data.transform_preview", operations=[
            {"op": "normalize", "columns": [" ID "], "mode": "integer"}
        ])
        assert integers["rows"][0][0] == "1"
        assert execute("data.transform_preview", operations=[])["rows"][0][0] == "001"
        assert not output.exists()

        for bad in [
            [{"op": "rename", "mapping": {" ID ": "Name"}}],
            [{"op": "select", "columns": ["unknown"]}],
            [{"op": "normalize", "columns": ["Name"], "mode": "integer"}],
            [{"op": "normalize", "columns": ["Date"], "mode": "date"}],
            [{"op": "filter", "column": "Name", "operator": "regex", "value": "a"}],
        ]:
            assert session.execute({"verb": "data.transform_export", "params": {"operations": bad}})["status"] == "error"
            assert not output.exists()

        exported = execute("data.transform_export", operations=operations)
        assert exported["row_count"] == 2 and exported["output"] == "transformed.tsv"
        assert exported["steps"] == preview["steps"]
        with output.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream, delimiter="\t"))
        assert rows == [preview["columns"], *execute("data.transform_preview", operations=operations)["rows"]]
        previous = output.read_bytes()
        assert session.execute({"verb": "data.transform_export", "params": {"operations": operations}})["status"] == "error"
        assert output.read_bytes() == previous and source.read_bytes() == original

        malformed = root / "malformed.csv"
        malformed.write_text("id,value\n1\n", encoding="utf-8")
        try:
            DataTransformSession(malformed)
        except ValueError:
            pass
        else:
            raise AssertionError("Malformed row was accepted.")
    print("Verified ordered transformations, numeric and date normalization, filtering, deduplication, preview, and protected CSV/TSV export.")


if __name__ == "__main__":
    main()
