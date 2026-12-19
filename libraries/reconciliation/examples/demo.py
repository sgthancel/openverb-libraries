"""Verify reconciliation against the installed distribution."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_reconciliation import load_manifest
from openverb_reconciliation.csv import ReconciliationSession


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        left = root / "left.csv"
        right = root / "right.tsv"
        output = root / "report.json"
        left.write_text("id,site,value\n001,A,12.00\n002,A,2\n003,A,3\n004,A,4\n004,A,5\n,A,6\n001,B,7\n", encoding="utf-8")
        right.write_text("ref\tlocation\tamount\n001\tA\t12.00\n002\tA\t2.0\n004\tA\t4\n005\tA\t5\n001\tB\t7\n006\t\t8\n", encoding="utf-8")
        original = (left.read_bytes(), right.read_bytes())
        session = ReconciliationSession(left, right, output, right_delimiter="\t")
        params = {"keys": {"id": "ref", "site": "location"}, "fields": {"value": "amount"}}
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb):
            response = session.execute({"verb": verb, "params": params})
            assert response["status"] == "success" and response["verb"] == verb, response
            assert set(response["data"]) == contract[verb]
            return response["data"]

        report = execute("reconciliation.compare")
        assert report["counts"] == {"matched": 2, "different": 1, "left_only": 1,
                                    "right_only": 1, "ambiguous": 1, "missing_key": 2}
        assert report["records"][0]["key"] == {"id": "001", "site": "A"}
        assert report["records"][1]["differences"] == [
            {"left_column": "value", "right_column": "amount", "left_value": "2", "right_value": "2.0"}
        ]
        assert report["records"][3]["left_rows"] == [4, 5]
        assert report["records"][3]["right_rows"] == [3]
        assert not output.exists()
        assert session.execute({"verb": "reconciliation.compare", "params": {"keys": {}, "fields": {}}})["status"] == "error"
        assert execute("reconciliation.export") == {"output": "report.json", "counts": report["counts"]}
        assert json.loads(output.read_text(encoding="utf-8")) == report
        previous = output.read_bytes()
        assert session.execute({"verb": "reconciliation.export", "params": params})["status"] == "error"
        assert output.read_bytes() == previous
        assert (left.read_bytes(), right.read_bytes()) == original
    print("Verified composite keys, exact differences, unmatched and ambiguous records, missing keys, and report export.")


if __name__ == "__main__":
    main()
