# Sales reference workflow

Turn a two-SKU order into a fulfilled sale and a draft invoice. Product Catalog supplies the price, Orders saves that price, Inventory records the stock movements, and Invoicing drafts the invoice using the saved order. Python Core governs the Orders calls and records receipts. The demo substitutes a fixture approval for a human reviewer.

From the repository root in a Python 3.11+ virtual environment:

```sh
python -m pip install -r examples/sales/requirements.txt
python examples/sales/demo.py
python -m unittest discover -s examples/sales -v
```

Retry with the same SQLite directory, stable order ID, and unchanged request and invoice inputs. Orders uses stable movement IDs for each SKU. The invoice ID is derived from the order ID. The stores commit independently, so an interrupted sale may be partially fulfilled or awaiting its invoice. The tests interrupt and resume after order creation, confirmation, a committed stock movement, fulfillment, and invoice creation. They check the movement history, final balances, and invoice count after a second retry.

The example uses one currency per order and drafts an invoice at the saved order total with no discounts or taxes. Issuing the invoice is a separate business action.
