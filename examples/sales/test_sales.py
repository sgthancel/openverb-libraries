import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from demo import seed
from openverb_inventory.inventory import InventorySession
from openverb_invoicing.invoicing import InvoiceSession
from openverb_product_catalog.catalog import CatalogSession
from sales import call, run_sale


class SalesTests(unittest.TestCase):
    def assert_sale(self, root, options):
        result = run_sale(root, **options)
        self.assertEqual(result["order"]["status"], "fulfilled")
        self.assertEqual(result["invoice"]["status"], "draft")
        self.assertEqual(result["invoice"]["totals"]["total_minor"], 7000)
        replay = run_sale(root, **options)
        self.assertEqual(replay["invoice"], result["invoice"])

        invoices = InvoiceSession(root / "invoices.sqlite")
        summaries = call(invoices, "invoice.list")["invoices"]
        self.assertEqual([item["invoice_id"] for item in summaries], ["sale:sale-001"])
        inventory = InventorySession(root / "inventory.sqlite")
        for sku, remaining in (("mug-blue", 8), ("mug-red", 7)):
            balance = call(inventory, "inventory.balance", sku=sku, location_id="warehouse")
            self.assertEqual(balance["balances"][0]["quantity"], remaining)
            moves = call(inventory, "inventory.history", sku=sku)["movements"]
            self.assertEqual(len(moves), 2)
            self.assertEqual(sum(move["source"] == "warehouse" for move in moves), 1)

    def test_end_to_end(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.assert_sale(root, seed(root))

    def test_resume_after_each_checkpoint(self):
        for target in ("order_created", "order_confirmed", "order_fulfilled", "invoice_created"):
            with self.subTest(target=target), TemporaryDirectory() as directory:
                root = Path(directory)
                options = seed(root)

                def interrupt(step):
                    if step == target:
                        raise RuntimeError("Interrupted")

                with self.assertRaisesRegex(RuntimeError, "Interrupted"):
                    run_sale(root, **options, checkpoint=interrupt)

                catalog = CatalogSession(root / "catalog.sqlite")
                call(catalog, "catalog.price.set", sku="mug-blue", currency="USD",
                     minor_unit=2, amount_minor=2000, expected_revision=1)
                self.assert_sale(root, options)

    def test_resume_after_inventory_commits_without_acknowledgment(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            options = seed(root)
            inventory = InventorySession(root / "inventory.sqlite")

            def interrupt(action):
                result = inventory.execute(action)
                if action["verb"] == "inventory.move" and result["status"] == "success":
                    raise RuntimeError("Lost stock acknowledgment")
                return result

            with self.assertRaises(RuntimeError):
                run_sale(root, **options, inventory_execute=interrupt)
            self.assertEqual(call(InvoiceSession(root / "invoices.sqlite"), "invoice.list")["invoices"], [])
            balance = call(inventory, "inventory.balance", sku="mug-blue", location_id="warehouse")
            self.assertEqual(balance["balances"][0]["quantity"], 8)
            self.assert_sale(root, options)

    def test_declined_approval_leaves_stock_and_invoices_untouched(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            options = seed(root)
            with self.assertRaisesRegex(RuntimeError, "orders.fulfill"):
                run_sale(root, **{**options, "approve": lambda _: False})
            self.assertEqual(call(InvoiceSession(root / "invoices.sqlite"), "invoice.list")["invoices"], [])
            inventory = InventorySession(root / "inventory.sqlite")
            for sku in ("mug-blue", "mug-red"):
                self.assertEqual(len(call(inventory, "inventory.history", sku=sku)["movements"]), 1)
            self.assert_sale(root, options)
