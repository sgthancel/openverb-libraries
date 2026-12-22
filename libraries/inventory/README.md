# OpenVerb Inventory

Track products, locations, stock balances and inventory movements using a host-selected SQLite database.

## Install

```sh
pip install openverb-inventory
```

```python
from openverb_inventory.inventory import InventorySession

inventory = InventorySession("inventory.sqlite")

def execute(verb, **params):
    return inventory.execute({"verb": verb, "params": params})

execute("inventory.register_product", sku="part-001", name="Replacement part", unit="item")
execute("inventory.register_location", location_id="warehouse", name="Warehouse")
execute("inventory.register_location", location_id="shop", name="Shop")
execute("inventory.move", movement_id="receipt-001", sku="part-001", quantity=10,
        destination="warehouse", reason="Supplier delivery")
execute("inventory.move", movement_id="transfer-001", sku="part-001", quantity=4,
        source="warehouse", destination="shop", reason="Replenish shop")
print(execute("inventory.balance", sku="part-001"))
```

| Verb | Behavior |
| --- | --- |
| `inventory.register_product` | Register a unique SKU with a name and fixed base unit. |
| `inventory.register_location` | Register a named stock location. |
| `inventory.list_products` | List product records. |
| `inventory.list_locations` | List stock locations. |
| `inventory.balance` | Inspect current stock at one location or across locations. |
| `inventory.move` | Receive, issue or transfer stock atomically. |
| `inventory.history` | Retrieve recorded movements and resulting balances. |

Quantities are positive whole base units up to 9,007,199,254,740,991, such as items, grams or milliliters. The host chooses one consistent base unit for every SKU. A receive movement has a destination, an issue has a source, and a transfer has two distinct locations. Insufficient stock and overflow are rejected. Both sides of a transfer and its history record are committed in one SQLite transaction. Movement IDs are stable caller-provided identifiers; repeating an identical movement returns its original result, and a conflicting reuse is rejected.

Records persist across sessions. Product and location IDs are immutable in this version. Browsing actions accept a limit and offset. The host chooses the database path and manages application authentication, approval of inventory changes, inventory counts, storage access and backups. This library tracks physical stock quantities and movement history.

Requires Python 3.11 or newer. Uses the published OpenVerb Python package and Python's built-in SQLite support. The runnable demo checks receiving, issuing, transferring, concurrent stock reductions, duplicate submissions, rollback, and persistent balances.
