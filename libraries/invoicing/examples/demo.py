"""Verify the installed Invoicing library with persistent invoice records."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_invoicing import load_manifest
from openverb_invoicing.invoicing import InvoiceSession, MAX_MONEY


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "invoices.sqlite"
        session = InvoiceSession(database)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        lines = [
            {"description": "Consulting", "quantity": "1.50", "unit_price_minor": 2001,
             "discount_minor": 2, "tax_minor": 300},
            {"description": "Materials", "quantity": 2, "unit_price_minor": 1000, "tax_minor": 100},
        ]
        amounts = {"currency": "USD", "minor_unit": 2, "lines": lines}
        calculated = execute("invoice.calculate", **amounts)
        assert calculated["lines"][0]["quantity"] == "1.5"
        assert calculated["lines"][0]["subtotal_minor"] == 3002
        assert calculated["totals"] == {"subtotal_minor": 5002, "discount_minor": 2,
                                       "net_minor": 5000, "tax_minor": 400, "total_minor": 5400}
        assert execute("invoice.calculate", currency="JPY", minor_unit=0,
                       lines=[{"description": "Fractional service", "quantity": "0.5", "unit_price_minor": 1}])["totals"]["total_minor"] == 1
        for bad in [
            {"quantity": "0"}, {"quantity": True}, {"quantity": 1.25}, {"quantity": "1.1234567"},
            {"discount_minor": 4000}, {"tax_minor": -1}, {"unit_price_minor": MAX_MONEY},
            {"unit_price_minor": True}, {"currency": "EUR"},
        ]:
            error("invoice.calculate", **{**amounts, "lines": [{**lines[0], **bad}]})
        error("invoice.calculate", currency="USD", minor_unit=True, lines=lines)
        error("invoice.calculate", currency="usd", minor_unit=2, lines=lines)
        error("invoice.calculate", currency="USD", minor_unit=2, lines=[{
            "description": "Large", "quantity": 1, "unit_price_minor": MAX_MONEY, "tax_minor": 1,
        }])

        draft = {"invoice_id": "first", "seller": "Independent supplier", "buyer": "Customer",
                 "invoice_date": "2026-02-01", "due_date": "2026-02-28", **amounts}
        created = execute("invoice.create", **draft)
        assert created["created"] and created["invoice"]["status"] == "draft"
        assert created["invoice"]["totals"] == calculated["totals"]
        assert not execute("invoice.create", **draft)["created"]
        error("invoice.create", **{**draft, "buyer": "Different"})
        error("invoice.create", **{**draft, "invoice_id": "invalid", "due_date": "2026-01-01"})
        error("invoice.create", **{**draft, "invoice_id": "invalid", "invoice_date": "2026-02-30"})
        assert len(execute("invoice.list")["invoices"]) == 1
        issued = execute("invoice.issue", invoice_id="first", invoice_number="INV-001")
        assert issued["changed"] and issued["invoice"]["status"] == "issued"
        assert not execute("invoice.issue", invoice_id="first", invoice_number="INV-001")["changed"]
        error("invoice.issue", invoice_id="first", invoice_number="INV-002")

        for invoice_id in ("second", "third"):
            execute("invoice.create", **{**draft, "invoice_id": invoice_id})
        error("invoice.issue", invoice_id="second", invoice_number="INV-001")

        def issue(invoice_id):
            worker = InvoiceSession(database)
            return worker.execute({"verb": "invoice.issue", "params": {
                "invoice_id": invoice_id, "invoice_number": "INV-002",
            }})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(issue, ("second", "third")))
        assert sum(result["status"] == "success" for result in results) == 1
        session = InvoiceSession(database)
        assert execute("invoice.get", invoice_id="first")["invoice"] == issued["invoice"]
        assert execute("invoice.list", status="issued")["invoices"][0]["invoice_number"] == "INV-001"
        assert execute("invoice.list", limit=1)["truncated"]
        assert len(execute("invoice.list", limit=1, offset=2)["invoices"]) == 1
        voided = execute("invoice.void", invoice_id="first", reason="Order cancelled")
        assert voided["invoice"]["status"] == "void" and voided["invoice"]["invoice_number"] == "INV-001"
        assert not execute("invoice.void", invoice_id="first", reason="Order cancelled")["changed"]
        error("invoice.void", invoice_id="first", reason="Changed reason")
        error("invoice.issue", invoice_id="first", invoice_number="INV-003")
        error("invoice.get", invoice_id="missing")
        assert not execute("invoice.create", **draft)["created"]
        assert execute("invoice.get", invoice_id="first")["invoice"] == voided["invoice"]
        print("Invoicing installed-package demo passed.")


if __name__ == "__main__":
    main()
