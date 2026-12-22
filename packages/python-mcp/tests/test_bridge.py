import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import UUID

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session
from openverb import ApprovalStore, create_runtime
from openverb_inventory import load_manifest
from openverb_inventory.inventory import InventorySession
from openverb_mcp import create_openverb_mcp_server
from openverb_spreadsheets import load_manifest as workbook_manifest
from openverb_spreadsheets.xlsx import WorkbookSession
from openpyxl import Workbook, load_workbook


ACTOR = {"id": "worker", "type": "service"}
CONTEXT = {"tenantId": "warehouse"}


def allow(*_):
    return {"decision": "allow", "reasons": ["authorized"]}


class BridgeTests(TestCase):
    def test_inventory_protocol_approval_and_identity(self):
        async def scenario():
            with TemporaryDirectory() as directory:
                session = InventorySession(Path(directory) / "inventory.sqlite")
                for verb, params in (
                    ("inventory.register_product", {"sku": "part", "name": "Part", "unit": "item"}),
                    ("inventory.register_location", {"location_id": "warehouse", "name": "Warehouse"}),
                ):
                    self.assertEqual(session.execute({"verb": verb, "params": params})["status"], "success")
                store = ApprovalStore(authorize_reviewer=lambda reviewer, approval, decision: reviewer["id"] == "manager")
                receipts = []
                approved = {}
                runtime = create_runtime(load_manifest(), executor=session.execute, policy=allow, approvals=store,
                                         requires_approval=lambda verb, request: bool(verb["effects"]),
                                         on_receipt=receipts.append)
                actor, context = ACTOR.copy(), CONTEXT.copy()
                server = create_openverb_mcp_server(
                    runtime=runtime, allowed_verb_ids=["inventory.balance", "inventory.move"], actor=actor, context=context,
                    approval_resolver=lambda request: approved.get(request["verbId"]),
                )
                actor["id"] = "changed"
                context["tenantId"] = "changed"
                async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
                    listing = await client.list_tools()
                    self.assertEqual([tool.name for tool in listing.tools], ["inventory.balance", "inventory.move"])
                    args = {"movement_id": "receipt-1", "sku": "part", "quantity": 4,
                            "destination": "warehouse", "reason": "Supplier receipt"}

                    async def invoke(verb, params, status, code=None):
                        result = await client.call_tool(verb, params)
                        payload = result.structuredContent
                        self.assertEqual(payload, json.loads(result.content[0].text))
                        self.assertEqual(payload["status"], status)
                        self.assertEqual(result.isError, status != "ok")
                        if code:
                            self.assertEqual(payload["code"], code)
                        if payload["receiptId"]:
                            UUID(payload["receiptId"])
                        return payload

                    async def stock():
                        result = await invoke("inventory.balance", {"sku": "part", "location_id": "warehouse"}, "ok")
                        return result["result"]["balances"][0]["quantity"]

                    unknown = await invoke("inventory.history", {}, "error", "UNKNOWN_TOOL")
                    self.assertIsNone(unknown["receiptId"])
                    await invoke("inventory.move", {**args, "actor": {"id": "manager"}}, "error", "EXECUTION_ERROR")
                    await invoke("inventory.move", {**args, "approval_id": "fake"}, "error", "EXECUTION_ERROR")
                    await invoke("inventory.move", args, "denied", "APPROVAL_REQUIRED")
                    self.assertEqual(await stock(), 0)
                    approval = runtime.request_approval({"verbId": "inventory.move", "args": args,
                                                         "actor": ACTOR, "context": CONTEXT})
                    store.decide(approval["id"], reviewer={"id": "manager", "type": "user"}, decision="approve")
                    approved["inventory.move"] = approval["id"]
                    await invoke("inventory.move", {**args, "quantity": 5}, "denied", "APPROVAL_MISMATCH")
                    await invoke("inventory.move", args, "ok")
                    await invoke("inventory.move", args, "denied", "APPROVAL_CONSUMED")
                    self.assertEqual(await stock(), 4)
                self.assertEqual(len(receipts), 8)
                self.assertEqual(len({receipt["executionId"] for receipt in receipts}), 8)
                self.assertTrue(all(receipt["actorId"] == "worker" and receipt["tenantId"] == "warehouse"
                                    for receipt in receipts))

        asyncio.run(scenario())

    def test_invalid_allowlist_and_policy_denial(self):
        async def scenario():
            runtime = create_runtime(load_manifest())
            runtime.register("inventory.balance", lambda _: self.fail("Policy must prevent handler execution"))
            for ids in ([], ["inventory.unknown"], ["inventory.balance", "inventory.balance"], [None]):
                with self.assertRaises(ValueError):
                    create_openverb_mcp_server(runtime=runtime, allowed_verb_ids=ids, actor=ACTOR)
            with self.assertRaises(ValueError):
                create_openverb_mcp_server(runtime=runtime, allowed_verb_ids=["inventory.balance"], actor={})
            server = create_openverb_mcp_server(runtime=runtime, allowed_verb_ids=["inventory.balance"], actor=ACTOR)
            async with create_connected_server_and_client_session(server) as client:
                response = await client.call_tool("inventory.balance", {"sku": "part"})
                self.assertEqual(response.structuredContent["code"], "POLICY_REQUIRED")
                self.assertTrue(response.isError)

        asyncio.run(scenario())

    def test_real_stdio_cli(self):
        async def scenario():
            with TemporaryDirectory() as directory:
                config = Path(directory) / "host.py"
                database = Path(directory) / "inventory.sqlite"
                config.write_text(
                    "from openverb import create_runtime\n"
                    "from openverb_inventory import load_manifest\n"
                    "from openverb_inventory.inventory import InventorySession\n"
                    f"session = InventorySession({str(database)!r})\n"
                    "runtime = create_runtime(load_manifest(), executor=session.execute, "
                    "policy=lambda *_: {'decision':'allow','reasons':[]})\n"
                    "MCP_OPTIONS = {'runtime': runtime, 'allowed_verb_ids': ['inventory.list_products'], "
                    "'actor': {'id':'stdio-client','type':'service'}}\n", encoding="utf-8")
                params = StdioServerParameters(command=sys.executable,
                                               args=["-m", "openverb_mcp.cli", "--config", str(config)])
                async with stdio_client(params) as (reader, writer):
                    async with ClientSession(reader, writer) as client:
                        await client.initialize()
                        listing = await client.list_tools()
                        self.assertEqual([tool.name for tool in listing.tools], ["inventory.list_products"])
                        response = await client.call_tool("inventory.list_products", {})
                        self.assertFalse(response.isError)
                        self.assertEqual(response.structuredContent["result"]["products"], [])
                        UUID(response.structuredContent["receiptId"])

        asyncio.run(scenario())

    def test_spreadsheet_adapter_confirmation(self):
        async def scenario():
            with TemporaryDirectory() as directory:
                source = Path(directory) / "source.xlsx"
                destination = Path(directory) / "output.xlsx"
                workbook = Workbook()
                workbook.active.title = "Data"
                workbook.active["A1"] = "original"
                workbook.save(source)
                workbook.close()
                session = WorkbookSession(source, destination)
                store = ApprovalStore(authorize_reviewer=lambda **_: True)
                host = {"approval": None, "preview": None}

                def execute(action):
                    return session.execute(action, approved_preview_id=host["preview"])

                runtime = create_runtime(workbook_manifest(), executor=execute, policy=allow, approvals=store)
                server = create_openverb_mcp_server(
                    runtime=runtime, allowed_verb_ids=["sheet.preview_update", "sheet.apply_update"],
                    actor=ACTOR, context=CONTEXT, approval_resolver=lambda request: host["approval"],
                )
                async with create_connected_server_and_client_session(server) as client:
                    preview = await client.call_tool("sheet.preview_update", {"sheet": "Data", "range": "A1", "values": [["updated"]]})
                    self.assertFalse(preview.isError)
                    preview_id = preview.structuredContent["result"]["preview_id"]
                    args = {"preview_id": preview_id}
                    request = {"verbId": "sheet.apply_update", "args": args, "actor": ACTOR, "context": CONTEXT}

                    def approve():
                        approval = runtime.request_approval(request)
                        store.decide(approval["id"], reviewer={"id": "human", "type": "user"}, decision="approve")
                        host["approval"] = approval["id"]

                    approve()
                    blocked = await client.call_tool("sheet.apply_update", args)
                    self.assertEqual(blocked.structuredContent["code"], "APPROVAL_REQUIRED")
                    self.assertFalse(destination.exists())
                    host["preview"] = preview_id
                    approve()
                    applied = await client.call_tool("sheet.apply_update", args)
                    self.assertFalse(applied.isError, applied)
                    output = load_workbook(destination)
                    try:
                        self.assertEqual(output["Data"]["A1"].value, "updated")
                    finally:
                        output.close()

        asyncio.run(scenario())
