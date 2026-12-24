"""Use the installed npm planner at action boundaries in both reference applications."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openverb import create_runtime
from openverb_invoicing import load_manifest as invoice_manifest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sales"))
from demo import seed
import sales
sys.path.insert(0, str(ROOT / "purchasing"))
from purchasing import PurchasingApp, read_json


def review(cli, definitions, verb, args):
    result = subprocess.run(["node", cli], input=json.dumps({
        "definitions": [definition for definition in definitions if definition["id"] == verb],
        "actions": [{"verb": verb, "params": args}],
    }), capture_output=True, text=True, encoding="utf-8", check=True)
    step, = json.loads(result.stdout)["steps"]
    assert (step["verbId"], step["args"]) == (verb, args)
    return step


def sales_plan(cli, root):
    observed = {}
    original_runtime = sales.create_runtime
    original_call = sales.call

    def runtime(*args, **kwargs):
        value = original_runtime(*args, **kwargs)
        execute = value.execute

        def checked(request, **options):
            verb = request["verbId"]
            observed[verb] = review(cli, value.introspect(), verb, request["args"])
            return execute(request, **options)

        value.execute = checked
        return value

    def call(session, verb, **params):
        if verb == "invoice.create":
            definitions = create_runtime(invoice_manifest()).introspect()
            observed[verb] = review(cli, definitions, verb, params)
        return original_call(session, verb, **params)

    with patch.object(sales, "create_runtime", runtime), patch.object(sales, "call", call):
        result = sales.run_sale(root, **seed(root))
    assert observed["orders.fulfill"]["requiresConfirmation"]
    assert observed["orders.create"]["args"]["lines"][0]["quantity"] == 2
    assert observed["invoice.create"]["args"]["invoice_id"] == "sale:sale-001"
    assert result["order"]["status"] == "fulfilled"
    assert result["invoice"]["totals"]["total_minor"] == 7000


def purchasing_plan(cli, root):
    app = PurchasingApp(root)
    observed = {}
    execute = app._call

    def checked(verb, params, **options):
        observed[verb] = review(cli, app.runtimes[verb].introspect(), verb, params)
        return execute(verb, params, **options)

    app._call = checked
    spec = read_json(ROOT / "purchasing/sample-plan.json")
    purchase_id = spec["purchase_id"]
    app.request_replenishment(spec)
    app.review(purchase_id, reviewer_id="manager", decision="approved", reason="Fixture review")
    app.order(purchase_id)
    for number, filename in enumerate(("first-delivery.json", "final-delivery.json"), 1):
        app.receive(purchase_id, f"delivery-{number}", "2026-01-15", read_json(ROOT / "purchasing" / filename))
    assert "purchase.review" in observed
    assert observed["inventory.move"]["effects"]
    assert observed["journal.post"]["effects"]
    result = app.status(purchase_id)
    assert result["stock"] == {"material": 20, "part": 10}
    assert result["ledger"]["balanced"]
    assert result["ledger"]["debit_minor"] == 2800


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        root = Path(folder)
        sales_plan(sys.argv[1], root)
        purchasing_plan(sys.argv[1], root / "purchasing")
    print("Installed Action Plan reviewed Sales and Purchasing requests before execution.")
