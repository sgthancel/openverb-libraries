# OpenVerb Python MCP

Expose selected Python OpenVerb verbs as tools to any MCP client. The bridge uses OpenVerb Core 0.2 for input validation, policy, approvals, execution and receipts, and the official MCP Python SDK for the protocol.

## Install

```bash
pip install openverb-mcp openverb-inventory
```

Create a trusted local Python configuration file, for example `inventory_host.py`:

```python
from openverb import create_runtime
from openverb_inventory import load_manifest
from openverb_inventory.inventory import InventorySession

inventory = InventorySession("inventory.sqlite")
runtime = create_runtime(
    load_manifest(),
    executor=inventory.execute,
    policy=lambda verb, actor, context: (
        {"decision": "allow", "reasons": ["read_only"]}
        if not verb["effects"] else
        {"decision": "deny", "reasons": ["write_forbidden"],
         "code": "FORBIDDEN", "message": "Writes are disabled."}
    ),
)

MCP_OPTIONS = {
    "runtime": runtime,
    "allowed_verb_ids": ["inventory.list_products", "inventory.balance"],
    "actor": {"id": "local-inventory-client", "type": "service"},
    "context": {"tenantId": "local"},
}
```

Run the server using an MCP client's stdio configuration:

```json
{
  "mcpServers": {
    "openverb-inventory": {
      "command": "openverb-python-mcp",
      "args": ["--config", "/absolute/path/to/inventory_host.py"]
    }
  }
}
```

Use the absolute executable path from your Python environment if the client cannot find `openverb-python-mcp`. Configuration files execute trusted local Python code. Keep protocol stdout reserved for MCP and send host logs to stderr.

## Embedded server and permissions

`create_openverb_mcp_server(**MCP_OPTIONS)` returns an official MCP `Server`. `start_openverb_stdio(**MCP_OPTIONS)` runs it over stdio. The host creates the library session, binds its public `execute` method to `create_runtime`, selects the public verbs in the explicit allowlist and supplies the authenticated actor and context. Run separate instances for different host identities or resources.

For write operations, configure the core runtime with an `ApprovalStore` and a `requires_approval` predicate as appropriate. Supply an optional `approval_resolver(request)` to the bridge. The resolver looks up an existing approval ID from the trusted host's review flow using the exact request, or returns `None`. The runtime checks and consumes the approval. The MCP client cannot supply an actor, context or approval ID through the protocol; tool arguments follow the library manifest.

Some adapters, including Spreadsheets, maintain their own preview confirmation. Bind the public adapter method so that its checks remain active. A host can separately supply its exact adapter approval after reviewing the preview, using a host-controlled wrapper. Core approvals alone do not bypass adapter confirmation. The bridge does not create or approve requests automatically.

Tool responses contain `status`, `receiptId`, and successful `result` or a failure `code`. OpenVerb execution errors use a generic code in the MCP response; the host's runtime receipt and event observers can retain detailed diagnostics. A refused unknown tool has no receipt because no runtime execution occurred. Synchronous library calls run serially on the server's event-loop thread to preserve existing session behavior.

## Verification

The compatibility suite uses installed Python Core 0.2 and the 30 published domain library versions 0.1.1. It exercises each library's own demo through MCP, including real parsing, file generation and SQLite operations, with fixture transports for external services. Separate tests cover the real stdio handshake, host identity, explicit allowlists, approval binding, replay protection and adapter confirmation.
