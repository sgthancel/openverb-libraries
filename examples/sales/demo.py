"""Run a two-SKU example using only published OpenVerb packages."""
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_inventory.inventory import InventorySession
from openverb_product_catalog.catalog import CatalogSession
from sales import call, run_sale


def seed(root):
    catalog = CatalogSession(root / "catalog.sqlite")
    inventory = InventorySession(root / "inventory.sqlite")
    call(inventory, "inventory.register_location", location_id="warehouse", name="Warehouse")
    call(catalog, "catalog.product.register", product_id="mug", title="Ceramic mug",
         description="", categories=[])
    for sku, price in (("mug-blue", 1250), ("mug-red", 1500)):
        call(catalog, "catalog.variant.register", product_id="mug", sku=sku, attributes={"color": sku})
        call(catalog, "catalog.price.set", sku=sku, currency="USD", minor_unit=2,
             amount_minor=price, expected_revision=0)
        call(inventory, "inventory.register_product", sku=sku, name=sku, unit="item")
        call(inventory, "inventory.move", movement_id=f"initial:{sku}", sku=sku,
             quantity=10, destination="warehouse", reason="Initial stock")
    return dict(order={"order_id": "sale-001", "customer_id": "buyer", "currency": "USD",
                       "location_id": "warehouse", "lines": [{"sku": "mug-blue", "quantity": 2},
                                                             {"sku": "mug-red", "quantity": 3}]},
                seller="Example Store", buyer="Example Customer", invoice_date="2026-01-01",
                due_date="2026-01-31", approve=lambda _: True)


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        root = Path(directory)
        result = run_sale(root, **seed(root))
        print(f"Order {result['order']['status']}; draft invoice {result['invoice']['invoice_id']} "
              f"totals {result['invoice']['totals']['total_minor']} USD minor units.")
