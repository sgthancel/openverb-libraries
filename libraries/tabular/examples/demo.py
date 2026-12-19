"""Verify the installed tabular package and its exported rows."""

import csv
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from openverb_tabular import load_manifest
from openverb_tabular.csv import TabularSession


def main():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "records.tsv"
        source.write_bytes(
            'id\tamount\tactive\tdate\tnote\n'
            '001\t12.50\ttrue\t2024-02-29\t"two\nlines"\n'
            '002\t\tFALSE\t2025-01-01\toptional amount\n'
            'bad\tNaN\tyes\t2025-02-29\tinvalid values\n'
            '003\t1\n'
            '\t10\ttrue\t2025-01-01\tmissing ID\n'.encode("utf-8-sig")
        )
        output = root / "validated.zip"
        original = source.read_bytes()
        session = TabularSession(source, output, delimiter="\t")
        schema = {
            "id": {"type": "integer", "required": True},
            "amount": {"type": "number", "required": False},
            "active": {"type": "boolean", "required": True},
            "date": {"type": "date", "required": True},
        }
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            response = session.execute({"verb": verb, "params": params})
            assert response["status"] == "success" and response["verb"] == verb, response
            assert set(response["data"]) == contract[verb]
            return response["data"]

        profile = execute("table.profile")
        assert profile["row_count"] == 5 and profile["malformed_count"] == 1
        assert profile["columns"][0]["blank_count"] == 1
        assert profile["columns"][1]["distinct_count"] == 3
        report = execute("table.validate", schema=schema)
        assert (report["accepted_count"], report["rejected_count"]) == (2, 3)
        assert [row["row_number"] for row in report["issues"]] == [3, 4, 5]
        assert report["issues"][1]["issues"] == [{"column": None, "code": "row_width"}]
        assert {item["column"] for item in report["issues"][0]["issues"]} == {"id", "amount", "active", "date"}
        assert session.execute({"verb": "table.validate", "params": {"schema": {"unknown": schema["id"]}}})["status"] == "error"
        assert not output.exists()

        assert execute("table.export_validated", schema=schema) == {
            "output": "validated.zip", "accepted_count": 2, "rejected_count": 3,
        }
        with ZipFile(output) as archive:
            assert set(archive.namelist()) == {"accepted.csv", "rejected.csv"}
            accepted = list(csv.reader(StringIO(archive.read("accepted.csv").decode("utf-8"), newline="")))
            rejected = list(csv.DictReader(StringIO(archive.read("rejected.csv").decode("utf-8"), newline="")))
        assert accepted[1] == ["001", "12.50", "true", "2024-02-29", "two\nlines"]
        assert accepted[2][1] == ""
        assert json.loads(rejected[1]["values_json"]) == ["003", "1"]
        assert len(rejected) == 3
        previous = output.read_bytes()
        assert session.execute({"verb": "table.export_validated", "params": {"schema": schema}})["status"] == "error"
        assert output.read_bytes() == previous and source.read_bytes() == original
    print("Verified tabular profiles, schema checks, malformed rows, preserved values, and accepted/rejected ZIP exports.")


if __name__ == "__main__":
    main()
