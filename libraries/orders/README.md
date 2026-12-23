# OpenVerb Orders

Persistent customer orders with exact Catalog price snapshots, stock validation, cancellation, and retry-safe fulfillment.

Install: `pip install openverb-orders`.

Use `OrdersSession(database, catalog=catalog.execute, inventory=inventory.execute)` with host-selected Product Catalog and Inventory sessions. Register a SKU in both libraries, set its price in Catalog, and establish Inventory stock at the intended fulfillment location.

| Verb | Behavior |
|---|---|
| orders.create | Snapshot active offers and quantities into a draft order |
| orders.get | Read the persisted order |
| orders.list | List orders with pagination |
| orders.confirm | Check current stock and confirm |
| orders.fulfill | Deduct each line through stable Inventory movement IDs |
| orders.cancel | Cancel a draft or confirmed order |

Run the example at `examples/demo.py`. The governed Core runtime can wrap the Orders manifest and session executor for policy, approvals and receipts. Fulfillment and cancellation require confirmation in the manifest.

Confirmation checks availability without reserving stock. Fulfillment commits individual Inventory movements and persists progress in Orders. If interrupted, retry the same order ID with the same session databases. A partially fulfilled order remains fulfilling until its remaining movements succeed. Cancellation is refused after fulfillment starts. Use a single Orders database per inventory/order ID namespace. Catalog price changes do not modify saved orders.
