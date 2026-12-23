"""Exercise installed Orders, Catalog and Inventory packages."""
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb import create_runtime
from openverb_product_catalog.catalog import CatalogSession
from openverb_inventory.inventory import InventorySession
from openverb_orders import load_manifest
from openverb_orders.orders import OrdersSession


def call(session, verb, **params):
    result = session.execute({"verb": verb, "params": params})
    assert result["status"] == "success", result
    return result["data"]


def fixture(root):
    catalog = CatalogSession(root / "catalog.sqlite")
    inventory = InventorySession(root / "inventory.sqlite")
    call(catalog, "catalog.product.register", product_id="p", title="Mug", description="", categories=[])
    call(catalog, "catalog.variant.register", product_id="p", sku="mug", attributes={})
    call(catalog, "catalog.price.set", sku="mug", currency="USD", minor_unit=2, amount_minor=1250, expected_revision=0)
    call(inventory, "inventory.register_product", sku="mug", name="Mug", unit="item")
    call(inventory, "inventory.register_location", location_id="warehouse", name="Warehouse")
    call(inventory, "inventory.move", movement_id="delivery", sku="mug", quantity=10, destination="warehouse", reason="Receipt")
    return catalog, inventory


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        catalog, inventory = fixture(root)
        orders = OrdersSession(root / "orders.sqlite", catalog=catalog.execute, inventory=inventory.execute)
        params = dict(order_id="o1", customer_id="c", currency="USD", location_id="warehouse",
                      lines=[{"sku":"mug","quantity":3}])
        created = call(orders,"orders.create",**params)
        assert created["order"]["total_minor"] == 3750
        assert not call(orders,"orders.create",**params)["created"]
        call(catalog,"catalog.price.set",sku="mug",currency="USD",minor_unit=2,amount_minor=1400,expected_revision=1)
        assert call(orders,"orders.get",order_id="o1")["order"]["total_minor"] == 3750
        call(orders,"orders.confirm",order_id="o1")
        call(orders,"orders.fulfill",order_id="o1")
        assert call(orders,"orders.fulfill",order_id="o1")["order"]["status"] == "fulfilled"
        assert call(inventory,"inventory.balance",sku="mug",location_id="warehouse")["balances"][0]["quantity"] == 7
        params["order_id"] = "o2"
        call(orders,"orders.create",**params)
        call(orders,"orders.cancel",order_id="o2")
        assert len(call(orders,"orders.list")["orders"]) == 2
        assert call(catalog,"catalog.offer.get",sku="mug",currency="USD")["price"]["amount_minor"] == 1400
        print("Orders, Inventory and Product Catalog integration passed.")


if __name__ == "__main__":
    main()
