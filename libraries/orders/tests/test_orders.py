import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from demo import call, fixture, main
from openverb_orders.orders import OrdersSession
from openverb_orders import load_manifest
from openverb import create_runtime, ApprovalStore


class OrdersTests(unittest.TestCase):
    def test_integration(self):
        main()

    def test_resume_after_committed_inventory_move(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            catalog, inventory = fixture(root)
            failed = False
            def interrupted(action):
                nonlocal failed
                result = inventory.execute(action)
                if action["verb"] == "inventory.move" and not failed:
                    failed = True
                    raise RuntimeError("Simulated lost acknowledgment")
                return result
            orders = OrdersSession(root/"orders.sqlite",catalog=catalog.execute,inventory=interrupted)
            call(orders,"orders.create",order_id="o",customer_id="c",currency="USD",location_id="warehouse",
                 lines=[{"sku":"mug","quantity":3}])
            call(orders,"orders.confirm",order_id="o")
            self.assertNotEqual(orders.execute({"verb":"orders.fulfill","params":{"order_id":"o"}})["status"],"success")
            self.assertEqual(call(orders,"orders.get",order_id="o")["order"]["status"],"fulfilling")
            self.assertNotEqual(orders.execute({"verb":"orders.cancel","params":{"order_id":"o"}})["status"],"success")
            orders = OrdersSession(root/"orders.sqlite",catalog=catalog.execute,inventory=inventory.execute)
            call(orders,"orders.fulfill",order_id="o")
            self.assertEqual(call(inventory,"inventory.balance",sku="mug",location_id="warehouse")["balances"][0]["quantity"],7)

    def test_governance(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            catalog, inventory = fixture(root)
            orders = OrdersSession(root/"orders.sqlite",catalog=catalog.execute,inventory=inventory.execute)
            call(orders,"orders.create",order_id="o",customer_id="c",currency="USD",location_id="warehouse",
                 lines=[{"sku":"mug","quantity":3}])
            call(orders,"orders.confirm",order_id="o")
            approvals = ApprovalStore(authorize_reviewer=lambda **_: True)
            runtime = create_runtime(load_manifest(),executor=orders.execute,approvals=approvals,
                                     policy=lambda *_: {"decision":"allow","reasons":["fixture"]})
            request = {"verbId":"orders.fulfill","args":{"order_id":"o"},"actor":{"id":"test","type":"service"},"context":{}}
            blocked = runtime.execute(request)
            self.assertFalse(blocked["ok"])
            approval = runtime.request_approval(request)
            approvals.decide(approval["id"],reviewer={"id":"reviewer","type":"user"},decision="approve")
            result = runtime.execute(request,approval_id=approval["id"])
            self.assertTrue(result["ok"],result)
            self.assertTrue(result["receipt"])
