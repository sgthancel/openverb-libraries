import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from openverb_accounting.accounting import AccountingSession
from openverb_inventory.inventory import InventorySession, MAX_QUANTITY
from openverb_procurement.procurement import ProcurementSession

from purchasing import PurchasingApp, WorkflowError, read_json, STOCK_ACCOUNT, PAYABLE_ACCOUNT


ROOT = Path(__file__).resolve().parent
SPEC = read_json(ROOT / "sample-plan.json")
PURCHASE = SPEC["purchase_id"]
FIRST = read_json(ROOT / "first-delivery.json")
FINAL = read_json(ROOT / "final-delivery.json")
DATE = "2026-01-15"


def execute(session, verb, **params):
    result = session.execute({"verb": verb, "params": params})
    if result["status"] != "success":
        raise AssertionError(result)
    return result["data"]


def request_and_order(app):
    app.request_replenishment(SPEC)
    app.review(PURCHASE, reviewer_id="manager", decision="approved", reason="Approved fixture")
    app.order(PURCHASE)


def finish(app):
    request_and_order(app)
    app.receive(PURCHASE, "first", DATE, FIRST)
    app.receive(PURCHASE, "final", DATE, FINAL)


class Interrupted(RuntimeError):
    pass


class PurchasingTests(unittest.TestCase):
    def assert_complete(self, workspace):
        app = PurchasingApp(workspace)
        result = app.status(PURCHASE)
        self.assertEqual(result["request"]["status"], "approved")
        self.assertEqual(result["order"]["status"], "received")
        self.assertEqual(result["stock"], {"material": 20, "part": 10})
        self.assertEqual([delivery["stage"] for delivery in result["deliveries"]], ["posted", "posted"])
        ledger = AccountingSession(Path(workspace) / "accounting.sqlite", currency="USD", minor_unit=2)
        self.assertEqual(execute(ledger, "account.balance", account_id=STOCK_ACCOUNT)["balance_minor"], 2800)
        self.assertEqual(execute(ledger, "account.balance", account_id=PAYABLE_ACCOUNT)["balance_minor"], -2800)
        self.assertTrue(result["ledger"]["balanced"])
        self.assertEqual(result["ledger"]["debit_minor"], result["ledger"]["credit_minor"])
        self.assertEqual(len(execute(ledger, "journal.list")["entries"]), 2)
        inventory = InventorySession(Path(workspace) / "inventory.sqlite")
        self.assertEqual(len(execute(inventory, "inventory.history")["movements"]), 3)
        procurement = ProcurementSession(Path(workspace) / "procurement.sqlite")
        self.assertEqual(len(execute(procurement, "purchase.list")["requests"]), 1)
        self.assertEqual(len(execute(procurement, "order.list")["orders"]), 1)
        self.assertEqual(len(execute(procurement, "order.receipts", order_id=result["order"]["order_id"])["receipts"]), 2)
        with closing(sqlite3.connect(Path(workspace) / "workflow.sqlite")) as db:
            receipts = [json.loads(row[0]) for row in db.execute("SELECT receipt FROM execution_receipts")]
        self.assertEqual(len({receipt["executionId"] for receipt in receipts}), len(receipts))
        self.assertTrue({"purchase.request", "purchase.review", "order.create", "order.receive", "inventory.move", "journal.post"}
                        <= {receipt["verbId"] for receipt in receipts if receipt["status"] == "ok"})

    def test_partial_receipts_and_exact_retries(self):
        with TemporaryDirectory() as workspace:
            app = PurchasingApp(workspace)
            request_and_order(app)
            first = app.receive(PURCHASE, "first", DATE, FIRST)
            self.assertEqual(first["order"]["status"], "partial")
            self.assertEqual(first["journal"]["total_minor"], 1300)
            self.assertEqual(app.status(PURCHASE)["stock"], {"material": 20, "part": 4})
            self.assertEqual(app.resume(PURCHASE, "first"), first)
            final = app.receive(PURCHASE, "final", DATE, FINAL)
            self.assertEqual(final["journal"]["total_minor"], 1500)
            self.assertEqual(app.resume(PURCHASE, "final"), final)
            finish(app)
            self.assert_complete(workspace)
            no_order = app.request_replenishment({**SPEC, "purchase_id": "stock-is-sufficient"})
            self.assertEqual(no_order["status"], "stock_sufficient")

    def test_resume_after_every_committed_business_step(self):
        steps = [(step, 1) for step in ("purchase.request", "purchase.review", "order.create", "order.receive",
                                       "inventory.move:material", "inventory.move:part", "journal.post")]
        steps += [(step, 2) for step in ("order.receive", "inventory.move:part", "journal.post")]
        for target, occurrence in steps:
            with self.subTest(step=target, occurrence=occurrence), TemporaryDirectory() as workspace:
                seen = 0

                def interrupt(step):
                    nonlocal seen
                    if step == target:
                        seen += 1
                        if seen == occurrence:
                            raise Interrupted(step)

                with self.assertRaises(Interrupted):
                    finish(PurchasingApp(workspace, after_step=interrupt))
                # Start a fresh host process equivalent and replay the identical plan.
                finish(PurchasingApp(workspace))
                self.assert_complete(workspace)

    def test_approval_rejection_and_conflicting_retries(self):
        with TemporaryDirectory() as workspace:
            app = PurchasingApp(workspace)
            app.request_replenishment(SPEC)
            with self.assertRaises(WorkflowError):
                app.order(PURCHASE)
            with self.assertRaises(WorkflowError):
                app.review(PURCHASE, reviewer_id=SPEC["requester_id"], decision="approved", reason="Self review")
            with self.assertRaises(WorkflowError):
                app.receive(PURCHASE, "first", DATE, FIRST)
            changed = copy.deepcopy(SPEC)
            changed["items"][0]["unit_price_minor"] += 1
            with self.assertRaises(WorkflowError):
                app.request_replenishment(changed)
            request_and_order(app)
            with self.assertRaises(WorkflowError):
                app.review(PURCHASE, reviewer_id="manager", decision="rejected", reason="Changed decision")
            with self.assertRaises(ValueError):
                app.receive(PURCHASE, "unknown", DATE, {"another-sku": 1})
            app.receive(PURCHASE, "first", DATE, FIRST)
            with self.assertRaises(WorkflowError):
                app.receive(PURCHASE, "first", "2026-01-16", FIRST)
            with self.assertRaises(WorkflowError):
                app.receive(PURCHASE, "first", DATE, {"part": 1})
            with self.assertRaises(WorkflowError):
                app.receive(PURCHASE, "over", DATE, {"part": 7})
            app.receive(PURCHASE, "final", DATE, FINAL)
            self.assert_complete(workspace)

    def test_rejected_request_never_orders(self):
        with TemporaryDirectory() as workspace:
            app = PurchasingApp(workspace)
            app.request_replenishment(SPEC)
            app.review(PURCHASE, reviewer_id="manager", decision="rejected", reason="Budget declined")
            with self.assertRaises(WorkflowError):
                app.order(PURCHASE)
            status = app.status(PURCHASE)
            self.assertEqual(status["request"]["status"], "rejected")
            self.assertEqual(status["stock"], {"material": 0, "part": 0})
            self.assertEqual(status["ledger"]["debit_minor"], 0)

    def test_concurrent_delivery_retries(self):
        with TemporaryDirectory() as workspace:
            request_and_order(PurchasingApp(workspace))
            with ThreadPoolExecutor(max_workers=2) as pool:
                calls = list(pool.map(lambda _: PurchasingApp(workspace).receive(PURCHASE, "first", DATE, FIRST), range(2)))
            self.assertEqual(calls[0]["journal"], calls[1]["journal"])
            PurchasingApp(workspace).receive(PURCHASE, "final", DATE, FINAL)
            self.assert_complete(workspace)

    def test_recover_real_stock_failure_after_goods_receipt(self):
        with TemporaryDirectory() as workspace:
            app = PurchasingApp(workspace)
            request_and_order(app)
            inventory = InventorySession(Path(workspace) / "inventory.sqlite")
            execute(inventory, "inventory.move", movement_id="external-stock", sku="part", quantity=MAX_QUANTITY,
                    destination="warehouse", reason="Fixture fills warehouse")
            with self.assertRaises(WorkflowError):
                app.receive(PURCHASE, "first", DATE, FIRST)
            status = app.status(PURCHASE)
            self.assertEqual(status["deliveries"][0]["stage"], "received")
            self.assertEqual(status["stock"], {"material": 20, "part": MAX_QUANTITY})
            self.assertEqual(status["ledger"]["debit_minor"], 0)
            execute(inventory, "inventory.move", movement_id="external-correction", sku="part", quantity=MAX_QUANTITY,
                    source="warehouse", reason="Fixture frees capacity")
            app = PurchasingApp(workspace)
            app.resume(PURCHASE, "first")
            self.assertEqual(app.status(PURCHASE)["stock"], {"material": 20, "part": 4})
            app.receive(PURCHASE, "final", DATE, FINAL)
            self.assertEqual(app.status(PURCHASE)["stock"], {"material": 20, "part": 10})
            self.assertEqual(app.status(PURCHASE)["ledger"]["debit_minor"], 2800)

    def test_currency_precision_and_stock_threshold(self):
        with TemporaryDirectory() as workspace:
            app = PurchasingApp(workspace, currency="JPY", minor_unit=0)
            spec = copy.deepcopy(SPEC)
            spec["purchase_id"] = "jpy"
            request = app.request_replenishment(spec)["request"]
            self.assertEqual((request["currency"], request["minor_unit"]), ("JPY", 0))
            app.review("jpy", reviewer_id="manager", decision="approved", reason="Approved")
            app.order("jpy")
            result = app.receive("jpy", "first", DATE, FIRST)
            self.assertEqual((result["journal"]["currency"], result["journal"]["minor_unit"]), ("JPY", 0))
            with self.assertRaises(ValueError):
                PurchasingApp(workspace, currency="USD", minor_unit=2)

    def test_reorders_only_below_threshold_and_freezes_quantity(self):
        with TemporaryDirectory() as workspace:
            app = PurchasingApp(workspace)
            inventory = InventorySession(Path(workspace) / "inventory.sqlite")
            execute(inventory, "inventory.register_location", location_id=SPEC["location_id"], name=SPEC["location_name"])
            for item, count in zip(SPEC["items"], (2, 5)):
                execute(inventory, "inventory.register_product", sku=item["sku"], name=item["name"], unit=item["unit"])
                execute(inventory, "inventory.move", movement_id=f"initial-{item['sku']}", sku=item["sku"],
                        quantity=count, destination=SPEC["location_id"], reason="Existing stock fixture")
            request = app.request_replenishment(SPEC)["request"]
            self.assertEqual([(line["line_id"], line["quantity"]) for line in request["lines"]], [("part", 8)])
            self.assertEqual(request["total_minor"], 2000)
            execute(inventory, "inventory.move", movement_id="stock-changed", sku="part", quantity=1,
                    destination=SPEC["location_id"], reason="Concurrent unrelated receipt")
            self.assertEqual(app.request_replenishment(SPEC)["request"]["lines"], request["lines"])

    def test_real_cli_across_processes(self):
        with TemporaryDirectory() as workspace:
            def command(*args, failed=False):
                result = subprocess.run([sys.executable, str(ROOT / "purchasing.py"), "--workspace", workspace, *args],
                                        capture_output=True, text=True, check=False, timeout=60)
                if failed:
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    return result.stderr
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)

            self.assertEqual(command("request", str(ROOT / "sample-plan.json"))["request"]["status"], "pending")
            command("order", PURCHASE, failed=True)
            command("review", PURCHASE, "--reviewer", "manager", "--decision", "approved", "--reason", "Approved fixture")
            command("order", PURCHASE)
            for delivery, filename in (("first", "first-delivery.json"), ("final", "final-delivery.json")):
                command("receive", PURCHASE, delivery, "--date", DATE, "--quantities", str(ROOT / filename))
            command("resume", PURCHASE, "first")
            self.assertEqual(command("status", PURCHASE)["stock"], {"material": 20, "part": 10})
            self.assert_complete(workspace)


if __name__ == "__main__":
    unittest.main()
