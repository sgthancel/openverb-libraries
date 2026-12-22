# OpenVerb Procurement

Manage suppliers, reviewed purchase requests, orders, and goods receipts in a persistent SQLite database.

```sh
pip install openverb-procurement
```

```python
from openverb_procurement.procurement import ProcurementSession

session = ProcurementSession("procurement.sqlite")

def execute(verb, **params):
    return session.execute({"verb": verb, "params": params})

execute("supplier.register", supplier_id="supplier-001", name="Independent supplier")
execute("purchase.request", request_id="request-001", requester_id="buyer",
        purpose="Replenish stock", currency="USD", minor_unit=2, lines=[
            {"line_id": "parts", "description": "Replacement parts", "unit": "item",
             "quantity": 10, "unit_price_minor": 250},
        ])
execute("purchase.review", request_id="request-001", reviewer_id="manager",
        decision="approved", reason="Reviewed")
execute("order.create", order_id="order-001", request_id="request-001", supplier_id="supplier-001")
execute("order.receive", order_id="order-001", receipt_id="delivery-001",
        lines=[{"line_id": "parts", "quantity": 4}])
print(execute("order.get", order_id="order-001"))
```

| Verb | Behavior |
| --- | --- |
| `supplier.register`, `supplier.list` | Register and browse suppliers. |
| `purchase.request` | Collect a request with line quantities and estimated prices. |
| `purchase.review` | Review a pending request. |
| `purchase.get`, `purchase.list` | Inspect purchase requests. |
| `order.create` | Create one order per approved request. |
| `order.get`, `order.list` | Inspect orders and remaining quantities. |
| `order.receive` | Record part or all of a delivery. |
| `order.receipts` | Retrieve receipt history. |
| `order.cancel` | Cancel an order with no recorded deliveries. |

Use stable identifiers and positive integer quantities in the selected base unit, such as items, grams or milliliters. Unit prices and totals are integer minor units with the currency and decimal precision supplied by the host. Request subtotals use quantity times unit price, and totals are bounded by 9,007,199,254,740,991.

Request data and review decisions are immutable. Each approved request can produce one order, whose quantities and prices come from the request. Receipts may cover a subset of order lines. Receipt recording and remaining quantity updates are transactional; excess receipts and conflicting identifier reuse are rejected. Repeating a receipt returns its original record and the current order.

The host manages authenticated identities, supplier verification, approval policies, external order transmission, and storage. A host can use a recorded receipt to update a separate inventory system.

Requires Python 3.11 or newer. The demo checks approval, partial deliveries, duplicates, rollback, concurrent receipts and persistent order state.
