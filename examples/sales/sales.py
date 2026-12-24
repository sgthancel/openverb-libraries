"""Compose published OpenVerb packages into a recoverable sale."""
from datetime import date

from openverb import ApprovalStore, create_runtime
from openverb_inventory.inventory import InventorySession
from openverb_invoicing.invoicing import InvoiceSession
from openverb_orders import load_manifest
from openverb_orders.orders import OrdersSession
from openverb_product_catalog.catalog import CatalogSession


def call(session, verb, **params):
    result = session.execute({"verb": verb, "params": params})
    if result["status"] != "success":
        raise RuntimeError(f"{verb}: {result}")
    return result["data"]


def run_sale(root, *, order, seller, buyer, invoice_date, due_date, approve,
             checkpoint=lambda _step: None, inventory_execute=None):
    """Retry with the same order, invoice inputs and persistent directory."""
    if date.fromisoformat(due_date) < date.fromisoformat(invoice_date):
        raise ValueError("Invoice due date precedes invoice date.")
    if not seller.strip() or not buyer.strip():
        raise ValueError("Seller and buyer names are required.")
    catalog = CatalogSession(root / "catalog.sqlite")
    inventory = InventorySession(root / "inventory.sqlite")
    invoices = InvoiceSession(root / "invoices.sqlite")
    orders = OrdersSession(root / "orders.sqlite", catalog=catalog.execute,
                           inventory=inventory_execute or inventory.execute)
    approvals = ApprovalStore(authorize_reviewer=lambda **_: True)
    runtime = create_runtime(load_manifest(), executor=orders.execute, approvals=approvals,
                             policy=lambda *_: {"decision": "allow", "reasons": ["sales_example"]})
    actor = {"id": "sales-example", "type": "service"}
    order_id = order["order_id"]
    receipts = []

    def execute(verb, params, *, review=False):
        request = {"verbId": verb, "args": params, "actor": actor, "context": {}}
        approval_id = None
        if review:
            approval = runtime.request_approval(request)
            decision = "approve" if approve(request) else "deny"
            approvals.decide(approval["id"], reviewer={"id": "sales-reviewer", "type": "user"},
                             decision=decision)
            approval_id = approval["id"]
        response = runtime.execute(request, approval_id=approval_id)
        if not response["ok"]:
            raise RuntimeError(f"{verb}: {response}")
        receipts.append(response["receipt"])
        return response["result"]["order"]

    record = execute("orders.create", order)
    checkpoint("order_created")
    if record["status"] == "draft":
        record = execute("orders.confirm", {"order_id": order_id})
    checkpoint("order_confirmed")

    invoice_lines = [
        {"description": f"{line['title']} ({line['sku']})", "quantity": line["quantity"],
         "unit_price_minor": line["unit_amount_minor"]}
        for line in record["lines"]
    ]
    amounts = {"currency": record["currency"], "minor_unit": record["minor_unit"], "lines": invoice_lines}
    calculated = call(invoices, "invoice.calculate", **amounts)
    if calculated["totals"]["total_minor"] != record["total_minor"]:
        raise RuntimeError("Invoice calculation disagrees with the order snapshot.")

    if record["status"] != "fulfilled":
        record = execute("orders.fulfill", {"order_id": order_id}, review=True)
    checkpoint("order_fulfilled")

    invoice = call(invoices, "invoice.create", invoice_id=f"sale:{order_id}", seller=seller,
                   buyer=buyer, invoice_date=invoice_date, due_date=due_date, **amounts)["invoice"]
    checkpoint("invoice_created")
    return {"order": record, "invoice": invoice, "order_receipts": receipts}
