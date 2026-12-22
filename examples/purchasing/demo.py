"""Run the purchasing reference workflow with published packages and disposable databases."""

from pathlib import Path
from tempfile import TemporaryDirectory

from purchasing import PurchasingApp, read_json


ROOT = Path(__file__).resolve().parent


def main():
    with TemporaryDirectory() as directory:
        app = PurchasingApp(directory)
        spec = read_json(ROOT / "sample-plan.json")
        purchase_id = spec["purchase_id"]
        request = app.request_replenishment(spec)["request"]
        print(f"Low stock -> purchase request: {request['status']}, {request['total_minor']} minor units")
        approval = app.review(purchase_id, reviewer_id="demo-manager", decision="approved", reason="Demo fixture review")
        print(f"Human review fixture: {approval['request']['status']}")
        order = app.order(purchase_id)["order"]
        print(f"Purchase order: {order['status']}")
        for delivery_id, filename in (("delivery-1", "first-delivery.json"), ("delivery-2", "final-delivery.json")):
            result = app.receive(purchase_id, delivery_id, "2026-01-15", read_json(ROOT / filename))
            print(f"{delivery_id}: {result['order']['status']}, {len(result['movements'])} stock movements, "
                  f"journal {result['journal']['total_minor']} minor units")
        # Reopen the database and simulate the operator retrying a completed delivery.
        app = PurchasingApp(directory)
        app.resume(purchase_id, "delivery-2")
        result = app.status(purchase_id)
        assert result["order"]["status"] == "received"
        assert result["stock"] == {"material": 20, "part": 10}
        assert result["ledger"]["balanced"] and result["ledger"]["debit_minor"] == result["ledger"]["credit_minor"] == 2800
        print(f"Verified stock {result['stock']}, balanced ledger and duplicate-free recovery.")


if __name__ == "__main__":
    main()
