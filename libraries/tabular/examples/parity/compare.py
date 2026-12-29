"""Compare archive contents with the published Python Tabular wheel."""
import csv
from io import StringIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from openverb_tabular.csv import TabularSession

source, js_zip, delimiter, raw_schema = sys.argv[1:]
schema = json.loads(raw_schema)
destination = Path(js_zip).with_suffix(".python.zip")
session = TabularSession(source, destination, delimiter=delimiter)


def execute(verb, **params):
    outcome = session.execute({"verb": verb, "params": params})
    assert outcome["status"] == "success", outcome
    return outcome["data"]


def archive_rows(path):
    with ZipFile(path) as archive:
        assert set(archive.namelist()) == {"accepted.csv", "rejected.csv"}
        accepted = archive.read("accepted.csv")
        rejected = list(csv.DictReader(StringIO(archive.read("rejected.csv").decode("utf-8"), newline="")))
    return accepted, [(row["row_number"], json.loads(row["issues_json"]),
                       json.loads(row["values_json"])) for row in rejected]


profile = execute("table.profile")
validation = execute("table.validate", schema=schema)
export = execute("table.export_validated", schema=schema)
assert archive_rows(js_zip) == archive_rows(destination)
print(json.dumps({"profile": profile, "validation": validation,
                  "accepted": export["accepted_count"], "rejected": export["rejected_count"]}))
