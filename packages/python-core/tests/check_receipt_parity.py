"""Compare semantic receipt fields against the installed JavaScript runtime."""

import json
from datetime import datetime
from pathlib import Path
import subprocess
import sys
from uuid import UUID

from openverb import create_runtime


def fail(_args):
    raise ValueError("Fixture failure.")


def policy(_verb, actor, _context):
    if actor["id"] == "viewer":
        return {"decision": "deny", "reasons": ["denied"], "code": "DENIED", "message": "Denied."}
    return {"decision": "allow", "reasons": ["allowed"]}


def stable(receipt):
    assert set(receipt) == {"executionId", "verbId", "verbVersion", "timestamp", "actorId",
                            "tenantId", "status", "durationMs"}
    UUID(receipt["executionId"])
    assert receipt["timestamp"].endswith("Z")
    datetime.fromisoformat(receipt["timestamp"].replace("Z", "+00:00"))
    assert type(receipt["durationMs"]) is int and receipt["durationMs"] >= 0
    return {key: value for key, value in receipt.items()
            if key not in ("executionId", "timestamp", "durationMs")}


def main():
    fixtures_path = Path(__file__).with_name("receipt-fixtures.json")
    fixtures = json.loads(fixtures_path.read_text(encoding="utf-8"))
    js = json.loads(subprocess.check_output(["node", sys.argv[1], str(fixtures_path)], text=True))
    runtime = create_runtime({"verbs": fixtures["verbs"]}, policy=policy)
    runtime.register("record.echo", lambda args: args)
    runtime.register("record.fail", fail)
    ids = set()
    for case, result in zip(fixtures["cases"], js):
        request = {key: value for key, value in case.items() if key not in ("name", "expected")}
        python_receipt = runtime.execute(request)["receipt"]
        assert case["name"] == result["name"]
        assert stable(python_receipt) == stable(result["receipt"]), (case["name"], python_receipt, result)
        assert python_receipt["status"] == case["expected"]
        ids.add(python_receipt["executionId"])
    assert len(ids) == len(fixtures["cases"]) == len(js)
    print(f"Python/JavaScript receipt parity passed for {len(ids)} shared fixtures.")


if __name__ == "__main__":
    main()
