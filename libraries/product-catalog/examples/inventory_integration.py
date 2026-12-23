"""Compose catalog offers and warehouse stock through published OpenVerb runtimes."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb import create_runtime
from openverb_inventory import load_manifest as inventory_manifest
from openverb_inventory.inventory import InventorySession
from openverb_product_catalog import load_manifest
from openverb_product_catalog.catalog import CatalogSession


def setup(session, verb, **params):
    result = session.execute({"verb": verb, "params": params})
    assert result["status"] == "success", result


def read_policy(verb, actor, context):
    if not verb["effects"]:
        return {"decision": "allow", "reasons": ["read_only"]}
    return {"decision": "deny", "reasons": ["write_forbidden"], "code": "FORBIDDEN", "message": "Writes are disabled."}


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        catalog = CatalogSession(root / "catalog.sqlite")
        inventory = InventorySession(root / "inventory.sqlite")
        sku = "mug-blue"
        setup(catalog, "catalog.product.register", product_id="mug", title="Ceramic mug", description="Reusable mug", categories=["drinkware"])
        setup(catalog, "catalog.variant.register", product_id="mug", sku=sku, attributes={"color": "blue"})
        setup(catalog, "catalog.price.set", sku=sku, currency="USD", minor_unit=2, amount_minor=1250, expected_revision=0)
        setup(inventory, "inventory.register_product", sku=sku, name="Mug stock item", unit="item")
        setup(inventory, "inventory.register_location", location_id="warehouse", name="Warehouse")
        setup(inventory, "inventory.move", movement_id="delivery-001", sku=sku, quantity=24, destination="warehouse", reason="Supplier receipt")

        actor = {"id": "storefront", "type": "service"}
        context = {"tenantId": "shop"}
        catalog_runtime = create_runtime(load_manifest(), executor=catalog.execute, policy=read_policy)
        inventory_runtime = create_runtime(inventory_manifest(), executor=inventory.execute, policy=read_policy)
        offer = catalog_runtime.execute({"verbId": "catalog.offer.get", "args": {"sku": sku, "currency": "USD"},
                                         "actor": actor, "context": context})
        stock = inventory_runtime.execute({"verbId": "inventory.balance", "args": {"sku": sku, "location_id": "warehouse"},
                                           "actor": actor, "context": context})
        assert offer["ok"] and stock["ok"], (offer, stock)
        assert offer["result"]["variant"]["sku"] == stock["result"]["sku"]
        assert offer["result"]["price"]["amount_minor"] == 1250
        assert stock["result"]["balances"][0]["quantity"] == 24
        print(json.dumps({"offer": offer["result"], "stock": stock["result"],
                          "receipts": [offer["receipt"], stock["receipt"]]}, indent=2))
        print("Catalog and Inventory integration passed.")


if __name__ == "__main__":
    main()
