"""Validate and export the actual dashboard CSV with the installed Tabular package."""
import csv
import json
from pathlib import Path
import sys
from io import StringIO
from zipfile import ZipFile

from openverb_tabular.csv import TabularSession

source = Path(sys.argv[1])
output = source.with_suffix(".zip")
result = TabularSession(source, output).execute({
    "verb": "table.export_validated",
    "params": {"schema": {
        "product": {"type": "string", "required": True},
        "revenue": {"type": "integer", "required": True},
    }},
})
assert result["status"] == "success", result
with ZipFile(output) as archive:
    rows = list(csv.DictReader(StringIO(archive.read("accepted.csv").decode("utf-8"))))
assert {row["product"]: int(row["revenue"]) for row in rows} == {"Mug": 7000, "Bowl": 1500}
print(json.dumps({"accepted": result["data"]["accepted_count"],
                  "rejected": result["data"]["rejected_count"],
                  "total": sum(int(row["revenue"]) for row in rows)}))
