"""Verify the installed Inventory library with real SQLite stock movements."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_inventory import load_manifest
from openverb_inventory.inventory import InventorySession, MAX_QUANTITY


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "inventory.sqlite"
        session = InventorySession(database)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        product = {"sku": "part-001", "name": "Replacement part", "unit": "item"}
        assert execute("inventory.register_product", **product)["created"]
        assert not execute("inventory.register_product", **product)["created"]
        error("inventory.register_product", **{**product, "unit": "gram"})
        execute("inventory.register_product", sku="bulk", name="Bulk material", unit="gram")
        for location in ("warehouse", "shop", "spare"):
            assert execute("inventory.register_location", location_id=location, name=location.title())["created"]
        assert execute("inventory.list_products", limit=1)["truncated"]
        assert execute("inventory.list_products", limit=1, offset=1)["products"][0]["sku"] == "part-001"
        assert len(execute("inventory.list_locations")["locations"]) == 3
        assert not execute("inventory.register_location", location_id="warehouse", name="Warehouse")["created"]
        error("inventory.register_location", location_id="warehouse", name="Different")
        assert execute("inventory.balance", sku="part-001", location_id="shop")["balances"][0]["quantity"] == 0

        receipt = {"movement_id": "receive", "sku": "part-001", "quantity": 10, "reason": "Supplier receipt",
                   "destination": "warehouse"}
        received = execute("inventory.move", **receipt)
        assert received["movement"]["destination_after"] == 10
        transfer = {"movement_id": "transfer", "sku": "part-001", "quantity": 4, "reason": "Replenish shop",
                    "source": "warehouse", "destination": "shop"}
        moved = execute("inventory.move", **transfer)["movement"]
        assert moved["source_after"] == 6 and moved["destination_after"] == 4
        issued = execute("inventory.move", movement_id="issue", sku="part-001", quantity=2,
                         reason="Fulfill request", source="shop")
        assert issued["movement"]["source_after"] == 2
        assert execute("inventory.move", **receipt) == {"movement": received["movement"], "created": False}
        error("inventory.move", **{**receipt, "quantity": 11})
        error("inventory.move", **{**transfer, "movement_id": "overdraw", "quantity": 7})
        error("inventory.move", **{**transfer, "movement_id": "unknown", "destination": "absent"})
        error("inventory.move", **{**transfer, "movement_id": "same", "destination": "warehouse"})
        error("inventory.move", **{**transfer, "movement_id": "bool", "quantity": True})
        assert execute("inventory.balance", sku="part-001", location_id="warehouse")["balances"][0]["quantity"] == 6
        assert execute("inventory.balance", sku="part-001", location_id="shop")["balances"][0]["quantity"] == 2
        assert len(execute("inventory.history")["movements"]) == 3

        execute("inventory.move", movement_id="bulk-receipt", sku="bulk", quantity=MAX_QUANTITY,
                destination="spare", reason="Initial stock")
        execute("inventory.move", movement_id="bulk-source", sku="bulk", quantity=1,
                destination="warehouse", reason="Additional stock")
        error("inventory.move", movement_id="overflow-transfer", sku="bulk", quantity=1, source="warehouse",
              destination="spare", reason="Overflow")
        assert execute("inventory.balance", sku="bulk", location_id="warehouse")["balances"][0]["quantity"] == 1

        # Separate sessions must serialize balance checks and updates.
        def issue(index):
            worker = InventorySession(database)
            return worker.execute({"verb": "inventory.move", "params": {
                "movement_id": f"concurrent-{index}", "sku": "part-001", "quantity": 4,
                "source": "warehouse", "reason": "Concurrent fulfillment",
            }})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(issue, range(2)))
        assert sum(result["status"] == "success" for result in results) == 1
        session = InventorySession(database)
        assert execute("inventory.balance", sku="part-001", location_id="warehouse")["balances"][0]["quantity"] == 2
        history = execute("inventory.history", sku="part-001")
        assert len(history["movements"]) == 4
        assert execute("inventory.history", sku="part-001", limit=2)["truncated"]
        assert execute("inventory.history", sku="part-001", limit=2, offset=2)["movements"] == history["movements"][2:]
        error("inventory.balance", sku="unknown")
        error("inventory.history", limit=0)
        print("Inventory installed-package demo passed.")


if __name__ == "__main__":
    main()
