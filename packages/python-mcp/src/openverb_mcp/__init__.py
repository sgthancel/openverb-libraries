"""MCP transport for governed OpenVerb Python runtimes."""

import json
import re

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool
from openverb.runtime import Runtime, request_snapshot
from openverb.validation import json_copy


def _reply(payload):
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload, allow_nan=False))],
        structuredContent=payload,
        isError=payload["status"] != "ok",
    )


def create_openverb_mcp_server(*, runtime, allowed_verb_ids, actor, context=None, approval_resolver=None):
    """Expose explicitly selected public verbs; identities and approvals are host-owned."""
    if not isinstance(runtime, Runtime):
        raise TypeError("Supply an OpenVerb governed runtime.")
    if not isinstance(allowed_verb_ids, (list, tuple)) or not allowed_verb_ids:
        raise ValueError("Supply a nonempty explicit verb allowlist.")
    if approval_resolver is not None and not callable(approval_resolver):
        raise TypeError("Approval resolver must be callable.")

    identity = request_snapshot({"verbId": "openverb.identity", "args": {}, "actor": actor,
                                 "context": {} if context is None else context})
    definitions = {verb["id"]: verb for verb in runtime.introspect()}
    tools = {}
    for verb_id in allowed_verb_ids:
        if not isinstance(verb_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", verb_id):
            raise ValueError("Invalid MCP tool name.")
        verb = definitions.get(verb_id)
        if (verb_id in tools or verb is None or verb["visibility"] != "public"
                or not isinstance(verb["inputSchema"], dict) or verb["inputSchema"].get("type") != "object"):
            raise ValueError(f"Only unique public verbs with object input schemas can be exposed: {verb_id}")
        tools[verb_id] = Tool(name=verb_id, description=verb["summary"], inputSchema=verb["inputSchema"])

    server = Server("openverb-python", version="0.1.0")

    @server.list_tools()
    async def list_tools():
        return [tool.model_copy(deep=True) for tool in tools.values()]

    # Core owns input validation so invalid arguments also receive an execution receipt.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        if name not in tools:
            return _reply({"status": "error", "code": "UNKNOWN_TOOL", "receiptId": None})
        try:
            request = request_snapshot({"verbId": name, "args": arguments,
                                        "actor": identity["actor"], "context": identity["context"]})
            approval_id = approval_resolver(json_copy(request)) if approval_resolver else None
            # Keep synchronous adapter dispatch on the host event-loop thread. Calls
            # do not interleave while an existing synchronous session is executing.
            outcome = runtime.execute(request, approval_id=approval_id)
            receipt_id = outcome["receipt"]["executionId"]
            if outcome["ok"]:
                return _reply({"status": "ok", "result": outcome["result"], "receiptId": receipt_id})
            if outcome.get("denied"):
                return _reply({"status": "denied", "code": outcome["reason"]["code"], "receiptId": receipt_id})
            return _reply({"status": "error", "code": "EXECUTION_ERROR", "receiptId": receipt_id})
        except Exception:
            return _reply({"status": "error", "code": "BRIDGE_ERROR", "receiptId": None})

    return server


async def start_openverb_stdio(**options):
    """Run the MCP server over standard input and output."""
    server = create_openverb_mcp_server(**options)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


__all__ = ["create_openverb_mcp_server", "start_openverb_stdio"]
