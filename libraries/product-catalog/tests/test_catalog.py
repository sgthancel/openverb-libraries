import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID

from mcp.shared.memory import create_connected_server_and_client_session
from openverb import ApprovalStore, create_runtime
from openverb_inventory import load_manifest as inventory_manifest
from openverb_inventory.inventory import InventorySession
from openverb_mcp import create_openverb_mcp_server
from openverb_product_catalog import load_manifest
from openverb_product_catalog.catalog import CatalogSession, MAX_AMOUNT


PRODUCT = {"product_id": "coat", "title": "Winter coat", "description": "Insulated jacket", "categories": ["outerwear"]}
SKU = "coat-black-m"
VARIANT = {"product_id": "coat", "sku": SKU, "attributes": {"size": "M", "color": "black"}}
PRICE = {"sku": SKU, "currency": "USD", "minor_unit": 2, "amount_minor": 12999, "expected_revision": 0}
ACTOR = {"id": "catalog-operator", "type": "user"}
CONTEXT = {"tenantId": "shop"}


def call(session, verb, **params):
    return session.execute({"verb": verb, "params": params})


def successful(session, verb, **params):
    result = call(session, verb, **params)
    if result["status"] != "success":
        raise AssertionError(result)
    return result["data"]


def seeded(path):
    catalog = CatalogSession(path)
    successful(catalog, "catalog.product.register", **PRODUCT)
    successful(catalog, "catalog.variant.register", **VARIANT)
    successful(catalog, "catalog.price.set", **PRICE)
    return catalog


def allow(*_):
    return {"decision": "allow", "reasons": ["authorized"]}


def request(verb, args):
    return {"verbId": verb, "args": args, "actor": ACTOR, "context": CONTEXT}


class CatalogTests(unittest.TestCase):
    def test_concurrent_revision_updates_and_retry(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.sqlite"
            catalog = seeded(path)

            def set_price(amount):
                session = CatalogSession(path)
                return call(session, "catalog.price.set", **{**PRICE, "amount_minor": amount, "expected_revision": 1})

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(set_price, (14000, 15000)))
            successes = [result for result in results if result["status"] == "success"]
            self.assertEqual(len(successes), 1)
            winner = successes[0]["data"]["price"]
            self.assertEqual(winner["revision"], 2)
            self.assertEqual(successful(catalog, "catalog.price.get", sku=SKU, currency="USD")["price"], winner)

            def repeat(_):
                session = CatalogSession(path)
                return successful(session, "catalog.price.set", **{**PRICE, "amount_minor": 16000, "expected_revision": 2})

            with ThreadPoolExecutor(max_workers=2) as pool:
                repeats = list(pool.map(repeat, range(2)))
            self.assertEqual(sum(result["changed"] for result in repeats), 1)
            self.assertEqual(repeats[0]["price"], repeats[1]["price"])
            self.assertEqual(repeats[0]["price"]["revision"], 3)

    def test_concurrent_sku_and_variant_identity(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.sqlite"
            catalog = seeded(path)

            def register(sku):
                return call(CatalogSession(path), "catalog.variant.register", product_id="coat", sku=sku,
                            attributes={"color": "blue", "size": "M"})

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(register, ("blue-one", "blue-two")))
            self.assertEqual(sum(result["status"] == "success" for result in results), 1)
            variants = successful(catalog, "catalog.variant.list", product_id="coat")["variants"]
            self.assertEqual(len(variants), 2)
            successful(catalog, "catalog.product.register", **{**PRODUCT, "product_id": "different"})
            self.assertEqual(call(catalog, "catalog.variant.register", **{**VARIANT, "product_id": "different"})["status"], "error")

    def test_price_validation_and_rollback(self):
        with TemporaryDirectory() as directory:
            catalog = seeded(Path(directory) / "catalog.sqlite")
            for changes in ({"minor_unit": 1}, {"amount_minor": -1}, {"amount_minor": 1.25}, {"amount_minor": True},
                            {"amount_minor": MAX_AMOUNT + 1}, {"expected_revision": True}, {"currency": "usd"},
                            {"currency": "USDD"}, {"sku": "unknown"}, {"currency": "EUR", "expected_revision": 1}):
                self.assertEqual(call(catalog, "catalog.price.set", **{**PRICE, **changes})["status"], "error", changes)
            # A failed write must not leave currency metadata behind.
            self.assertEqual(call(catalog, "catalog.price.set", **{**PRICE, "currency": "JPY", "minor_unit": 2,
                                                                  "expected_revision": 5})["status"], "error")
            yen = successful(catalog, "catalog.price.set", **{**PRICE, "currency": "JPY", "minor_unit": 0,
                                                               "amount_minor": MAX_AMOUNT})["price"]
            self.assertEqual((yen["minor_unit"], yen["amount_minor"]), (0, MAX_AMOUNT))
            self.assertEqual(successful(catalog, "catalog.price.get", sku=SKU, currency="USD")["price"]["amount_minor"], 12999)
            self.assertEqual(len(successful(catalog, "catalog.price.list", sku=SKU)["prices"]), 2)

    def test_public_catalog_inventory_composition(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = seeded(root / "catalog.sqlite")
            inventory = InventorySession(root / "inventory.sqlite")
            successful(inventory, "inventory.register_product", sku=SKU, name="Warehouse coat stock", unit="item")
            successful(inventory, "inventory.register_location", location_id="warehouse", name="Warehouse")
            successful(inventory, "inventory.move", movement_id="opening", sku=SKU, quantity=9, destination="warehouse",
                       reason="Supplier receipt")
            catalog_runtime = create_runtime(load_manifest(), executor=catalog.execute, policy=allow)
            inventory_runtime = create_runtime(inventory_manifest(), executor=inventory.execute, policy=allow)

            def offer_and_stock():
                offer = catalog_runtime.execute(request("catalog.offer.get", {"sku": SKU, "currency": "USD"}))
                balance = inventory_runtime.execute(request("inventory.balance", {"sku": SKU, "location_id": "warehouse"}))
                self.assertTrue(offer["ok"], offer)
                self.assertTrue(balance["ok"], balance)
                self.assertEqual(offer["result"]["variant"]["sku"], balance["result"]["sku"])
                UUID(offer["receipt"]["executionId"])
                UUID(balance["receipt"]["executionId"])
                return offer["result"], balance["result"]["balances"][0]["quantity"]

            offer, stock = offer_and_stock()
            self.assertEqual((offer["price"]["amount_minor"], stock), (12999, 9))
            self.assertNotIn("stock", offer)
            update = catalog_runtime.execute(request("catalog.product.update", {**PRODUCT, "title": "New display title",
                                                                                "expected_revision": 1, "active": True}))
            self.assertTrue(update["ok"], update)
            self.assertTrue(catalog_runtime.execute(request("catalog.price.set", {**PRICE, "expected_revision": 1,
                                                                                   "amount_minor": 15000}))["ok"])
            self.assertTrue(inventory_runtime.execute(request("inventory.move", {"movement_id": "issue", "sku": SKU,
                                                                                 "quantity": 2, "source": "warehouse",
                                                                                 "reason": "Fulfilled order"}))["ok"])
            offer, stock = offer_and_stock()
            self.assertEqual((offer["product"]["title"], offer["price"]["amount_minor"], stock), ("New display title", 15000, 7))
            self.assertEqual(successful(inventory, "inventory.list_products")["products"][0]["name"], "Warehouse coat stock")
            successful(catalog, "catalog.variant.register", product_id="coat", sku="catalog-only", attributes={"size": "L"})
            self.assertEqual(call(inventory, "inventory.balance", sku="catalog-only")["status"], "error")
            successful(inventory, "inventory.register_product", sku="stock-only", name="Inventory-only product", unit="gram")
            self.assertEqual(call(catalog, "catalog.variant.get", sku="stock-only")["status"], "error")

    def test_core_governance_and_exact_approval(self):
        with TemporaryDirectory() as directory:
            catalog = seeded(Path(directory) / "catalog.sqlite")
            store = ApprovalStore(authorize_reviewer=lambda reviewer, approval, decision: reviewer["id"] == "manager")
            receipts = []
            runtime = create_runtime(load_manifest(), executor=catalog.execute, policy=allow, approvals=store,
                                     requires_approval=lambda verb, request: bool(verb["effects"]), on_receipt=receipts.append)
            change = request("catalog.price.set", {**PRICE, "expected_revision": 1, "amount_minor": 19999})
            denied = runtime.execute(change)
            self.assertEqual(denied["reason"]["code"], "APPROVAL_REQUIRED")
            pending = runtime.request_approval(change)
            with self.assertRaises(ValueError):
                store.decide(pending["id"], reviewer=ACTOR, decision="approve")
            store.decide(pending["id"], reviewer={"id": "manager", "type": "user"}, decision="approve")
            wrong = runtime.execute(request("catalog.price.set", {**change["args"], "amount_minor": 999}), approval_id=pending["id"])
            self.assertEqual(wrong["reason"]["code"], "APPROVAL_MISMATCH")
            self.assertTrue(runtime.execute(change, approval_id=pending["id"])["ok"])
            self.assertEqual(runtime.execute(change, approval_id=pending["id"])["reason"]["code"], "APPROVAL_CONSUMED")
            malformed = runtime.execute(request("catalog.price.get", {"sku": SKU, "currency": "USD", "extra": True}))
            self.assertFalse(malformed["ok"])
            self.assertEqual(malformed["receipt"]["status"], "error")
            self.assertEqual(successful(catalog, "catalog.price.get", sku=SKU, currency="USD")["price"]["amount_minor"], 19999)
            self.assertEqual(len({receipt["executionId"] for receipt in receipts}), 5)
            self.assertTrue(all(receipt["verbVersion"] == "0.1.0" for receipt in receipts))

    def test_published_mcp_bridge(self):
        async def scenario():
            with TemporaryDirectory() as directory:
                catalog = seeded(Path(directory) / "catalog.sqlite")
                runtime = create_runtime(load_manifest(), executor=catalog.execute, policy=allow,
                                         requires_approval=lambda verb, request: bool(verb["effects"]))
                server = create_openverb_mcp_server(runtime=runtime, allowed_verb_ids=["catalog.offer.get", "catalog.price.set"],
                                                   actor=ACTOR, context=CONTEXT)
                async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
                    listing = await client.list_tools()
                    self.assertEqual({tool.name for tool in listing.tools}, {"catalog.offer.get", "catalog.price.set"})
                    offer = await client.call_tool("catalog.offer.get", {"sku": SKU, "currency": "USD"})
                    self.assertFalse(offer.isError)
                    self.assertEqual(offer.structuredContent["result"]["price"]["amount_minor"], 12999)
                    UUID(offer.structuredContent["receiptId"])
                    denied = await client.call_tool("catalog.price.set", {**PRICE, "amount_minor": 15000, "expected_revision": 1})
                    self.assertTrue(denied.isError)
                    self.assertEqual(denied.structuredContent["code"], "APPROVAL_REQUIRED")
                    unknown = await client.call_tool("catalog.variant.get", {"sku": SKU})
                    self.assertEqual(unknown.structuredContent["code"], "UNKNOWN_TOOL")
                    self.assertEqual(successful(catalog, "catalog.price.get", sku=SKU, currency="USD")["price"]["amount_minor"], 12999)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
