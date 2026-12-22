"""Verify the installed Procurement library against persistent SQLite records."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_procurement import load_manifest
from openverb_procurement.procurement import MAX_AMOUNT, ProcurementSession


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "procurement.sqlite"
        session = ProcurementSession(database)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        assert execute("supplier.register", supplier_id="supplier", name="Independent supplier")["created"]
        assert not execute("supplier.register", supplier_id="supplier", name="Independent supplier")["created"]
        error("supplier.register", supplier_id="supplier", name="Different")
        execute("supplier.register", supplier_id="other", name="Second supplier")
        assert execute("supplier.list", limit=1)["truncated"]
        lines = [
            {"line_id": "parts", "description": "Replacement parts", "unit": "item", "quantity": 10, "unit_price_minor": 250},
            {"line_id": "bulk", "description": "Material", "unit": "gram", "quantity": 20, "unit_price_minor": 15},
        ]
        request = {"request_id": "request", "requester_id": "buyer", "purpose": "Replenishment",
                   "currency": "USD", "minor_unit": 2, "lines": lines}
        created = execute("purchase.request", **request)
        assert created["request"]["total_minor"] == 2800
        assert not execute("purchase.request", **request)["created"]
        error("purchase.request", **{**request, "purpose": "Changed"})
        for invalid in (
            [lines[0], lines[0]], [{**lines[0], "quantity": True}],
            [{**lines[0], "quantity": -1}], [{**lines[0], "unit_price_minor": MAX_AMOUNT}],
        ):
            error("purchase.request", **{**request, "request_id": "bad", "lines": invalid})
        error("order.create", order_id="order", request_id="request", supplier_id="supplier")
        approval = {"request_id": "request", "reviewer_id": "manager", "decision": "approved", "reason": "Reviewed"}
        assert execute("purchase.review", **approval)["changed"]
        assert not execute("purchase.review", **approval)["changed"]
        error("purchase.review", **{**approval, "decision": "rejected"})
        error("order.create", order_id="order", request_id="request", supplier_id="unknown")
        order = {"order_id": "order", "request_id": "request", "supplier_id": "supplier"}
        assert execute("order.create", **order)["created"]
        assert not execute("order.create", **order)["created"]
        error("order.create", **{**order, "order_id": "another"})
        error("order.create", **{**order, "supplier_id": "other"})
        assert execute("purchase.get", request_id="request")["request"]["status"] == "approved"

        receipt = {"order_id": "order", "receipt_id": "receipt-1",
                   "lines": [{"line_id": "parts", "quantity": 4}, {"line_id": "bulk", "quantity": 20}]}
        result = execute("order.receive", **receipt)
        assert result["created"] and result["order"]["status"] == "partial"
        assert not execute("order.receive", **{**receipt, "lines": list(reversed(receipt["lines"]))})["created"]
        error("order.receive", **{**receipt, "lines": [{"line_id": "parts", "quantity": 1}]})
        error("order.receive", order_id="order", receipt_id="over", lines=[{"line_id": "parts", "quantity": 7}])
        error("order.receive", order_id="order", receipt_id="unknown", lines=[
            {"line_id": "parts", "quantity": 1}, {"line_id": "unknown", "quantity": 1}])
        assert execute("order.get", order_id="order")["order"]["lines"][0]["received_quantity"] == 4
        assert len(execute("order.receipts", order_id="order")["receipts"]) == 1
        error("order.cancel", order_id="order", reason="Too late")

        def receive(index):
            worker = ProcurementSession(database)
            return worker.execute({"verb": "order.receive", "params": {
                "order_id": "order", "receipt_id": f"final-{index}",
                "lines": [{"line_id": "parts", "quantity": 6}],
            }})

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(receive, range(2)))
        assert sum(outcome["status"] == "success" for outcome in outcomes) == 1
        session = ProcurementSession(database)
        completed = execute("order.get", order_id="order")["order"]
        assert completed["status"] == "received"
        assert all(line["remaining_quantity"] == 0 for line in completed["lines"])
        assert execute("order.receipts", order_id="order", limit=1)["truncated"]
        assert execute("order.list", status="received")["orders"][0]["order_id"] == "order"
        assert not execute("order.receive", **receipt)["created"]

        execute("purchase.request", **{**request, "request_id": "cancel"})
        execute("purchase.review", **{**approval, "request_id": "cancel"})
        execute("order.create", order_id="cancel", request_id="cancel", supplier_id="supplier")
        assert execute("order.cancel", order_id="cancel", reason="No longer needed")["changed"]
        assert not execute("order.cancel", order_id="cancel", reason="No longer needed")["changed"]
        error("order.receive", order_id="cancel", receipt_id="late", lines=[{"line_id": "parts", "quantity": 1}])
        execute("purchase.request", **{**request, "request_id": "rejected"})
        execute("purchase.review", **{**approval, "request_id": "rejected", "decision": "rejected"})
        error("order.create", order_id="rejected", request_id="rejected", supplier_id="supplier")
        assert len(execute("purchase.list", status="rejected")["requests"]) == 1
        assert len(execute("order.list")["orders"]) == 2
        print("Procurement installed-package demo passed.")


if __name__ == "__main__":
    main()
