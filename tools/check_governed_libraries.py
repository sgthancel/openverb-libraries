"""Exercise governed calls against the installed Inventory adapter and SQLite."""

from pathlib import Path
from tempfile import TemporaryDirectory

from openverb import ApprovalStore, create_runtime
from openverb_inventory import load_manifest
from openverb_inventory.inventory import InventorySession


def main():
    with TemporaryDirectory() as directory:
        session = InventorySession(Path(directory) / "inventory.sqlite")
        for verb, params in (
            ("inventory.register_product", {"sku": "part", "name": "Part", "unit": "item"}),
            ("inventory.register_location", {"location_id": "warehouse", "name": "Warehouse"}),
        ):
            assert session.execute({"verb": verb, "params": params})["status"] == "success"

        store = ApprovalStore(authorize_reviewer=lambda reviewer, approval, decision: reviewer["id"] == "manager")
        receipts = []
        runtime = create_runtime(
            load_manifest(), executor=session.execute, approvals=store,
            policy=lambda verb, actor, context: {"decision": "allow", "reasons": ["authorized"]},
            requires_approval=lambda verb, request: bool(verb["effects"]),
            on_receipt=receipts.append,
        )
        actor = {"id": "worker", "type": "user"}
        context = {"tenantId": "warehouse"}
        move = {"verbId": "inventory.move", "actor": actor, "context": context,
                "args": {"movement_id": "receipt-1", "sku": "part", "quantity": 4,
                         "destination": "warehouse", "reason": "Supplier receipt"}}
        balance = {"verbId": "inventory.balance", "actor": actor, "context": context,
                   "args": {"sku": "part", "location_id": "warehouse"}}

        def stock():
            response = runtime.execute(balance)
            assert response["ok"], response
            return response["result"]["balances"][0]["quantity"]

        assert runtime.execute(move)["reason"]["code"] == "APPROVAL_REQUIRED"
        assert stock() == 0
        approval = runtime.request_approval(move)
        store.decide(approval["id"], reviewer={"id": "manager", "type": "user"}, decision="approve")
        response = runtime.execute(move, approval_id=approval["id"])
        assert response["ok"], response
        assert response["receipt"]["verbVersion"] == "0.1.1"
        assert stock() == 4
        assert runtime.execute(move, approval_id=approval["id"])["reason"]["code"] == "APPROVAL_CONSUMED"
        assert stock() == 4
        assert len({receipt["executionId"] for receipt in receipts}) == len(receipts) == 6
    print("Governed Inventory: exact approval, audited receipts and unchanged stock on replay passed.")


if __name__ == "__main__":
    main()
