# OpenVerb Invoicing

Calculate invoice totals and manage persistent draft, issued, and void invoice records.

```sh
pip install openverb-invoicing
```

```python
from openverb_invoicing.invoicing import InvoiceSession

session = InvoiceSession("invoices.sqlite")
draft = session.execute({
    "verb": "invoice.create",
    "params": {
        "invoice_id": "order-001",
        "seller": "Independent supplier",
        "buyer": "Customer",
        "invoice_date": "2026-02-01",
        "due_date": "2026-02-28",
        "currency": "USD",
        "minor_unit": 2,
        "lines": [
            {"description": "Consulting", "quantity": "1.5", "unit_price_minor": 2000,
             "discount_minor": 100, "tax_minor": 290},
        ],
    },
})
issued = session.execute({
    "verb": "invoice.issue",
    "params": {"invoice_id": "order-001", "invoice_number": "INV-001"},
})
print(issued)
```

| Verb | Behavior |
| --- | --- |
| `invoice.calculate` | Validate line items and calculate totals without storing a record. |
| `invoice.create` | Store an immutable draft invoice with a stable ID. |
| `invoice.get` | Retrieve an invoice and its recorded lifecycle. |
| `invoice.list` | List invoice summaries with optional status filtering and pagination. |
| `invoice.issue` | Assign a unique invoice number and mark a draft issued. |
| `invoice.void` | Retain an invoice and mark it void with a recorded reason. |

Monetary values are nonnegative integers in the host-selected currency's minor units, bounded by 9,007,199,254,740,991. The currency code and decimal-place count are supplied by the host. Enter quantities as positive integers or exact decimal strings with up to six fractional places. Subtotals are rounded half up per line using integer arithmetic. Discounts and taxes are explicit line amounts supplied by the host. The library calculates subtotal, discount, net, tax, and final total and rejects discounts exceeding subtotal and overflow.

An invoice ID identifies exactly one invoice document. Repeating creation with identical normalized contents returns the existing record; changed contents are rejected. Invoice numbers are unique within the database and remain reserved after voiding. Lifecycle changes are transactional. Invoice records contain seller and buyer display names, dates, lines, totals, and lifecycle timestamps. The host determines the required business fields, applicable tax amounts, numbering rules, authorization, and any jurisdiction-specific issuance or cancellation procedures. This package provides invoice data and arithmetic for application integrations.

Requires Python 3.11 or newer and the published OpenVerb Python package. The included demo checks fractional quantities, rounding, discounts, taxes, duplicate IDs, concurrent numbering, lifecycle transitions, and persistence.
