import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createOpenVerbMcpServer } from "@openverb/mcp";
import { createRuntime } from "@openverb/runtime";
import { ReceiptStore } from "@openverb/receipt-store";

const dir = mkdtempSync(join(tmpdir(), "openverb-receipts-"));
const path = join(dir, "receipts.sqlite");
const store = new ReceiptStore(path);
const actor = { id: "reader", type: "user" };
const context = { tenantId: "fixture" };
const schema = { type: "object", properties: {}, additionalProperties: false };
const verbs = ["note.read", "note.update"].map((id) => ({
  id, version: "0.1.0", summary: id, handler: id, visibility: "public",
  inputSchema: schema, outputSchema: schema, effects: id === "note.update" ? ["note.write"] : [],
}));
const runtime = {
  async execute(request) {
    const result = await createRuntime({
      verbs,
      policy: async (verb) => verb.effects.length
        ? { decision: "deny", code: "READ_ONLY", message: "Read-only actor.", reasons: [] }
        : { decision: "allow", reasons: [] },
      handlers: { "note.read": async () => ({}) },
    }).execute(request);
    store.record(result.receipt);
    return result;
  },
};
const server = createOpenVerbMcpServer({ runtime, verbs, actor, context, allowedVerbIds: verbs.map((v) => v.id) });
const client = new Client({ name: "receipt-store-demo", version: "0.1.0" });
const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();

let readId, deniedId;
try {
  await server.connect(serverTransport);
  await client.connect(clientTransport);
  const read = await client.callTool({ name: "note.read" });
  const denied = await client.callTool({ name: "note.update" });
  assert.equal(read.structuredContent.status, "ok");
  assert.equal(denied.structuredContent.status, "denied");
  readId = read.structuredContent.receiptId;
  deniedId = denied.structuredContent.receiptId;
  assert.notEqual(readId, deniedId);
  const original = store.get(readId);
  assert.equal(original.verbId, "note.read");
  store.record({ ...original, args: { value: "discarded" } });
  assert.deepEqual(store.get(readId), original);
  assert.throws(() => store.record({ ...original, status: "error" }), /different receipt/);
  assert.equal(store.get("missing"), null);
  assert.throws(() => store.list({ limit: 0 }), RangeError);
  assert.equal(store.list().length, 2);
  await client.close();
  await server.close();
  store.close();

  const reopened = new ReceiptStore(path);
  try {
    assert.equal(reopened.get(readId).status, "ok");
    assert.equal(reopened.get(deniedId).status, "denied");
    assert.deepEqual(reopened.list({ status: "denied", tenantId: "fixture", verbId: "note.update" })
      .map(({ executionId }) => executionId), [deniedId]);
    assert.deepEqual(reopened.list({ tenantId: "elsewhere" }), []);
    assert.equal(reopened.list({ limit: 1 }).length, 1);
  } finally {
    reopened.close();
  }
  console.log("Verified allowed and denied MCP receipts, durable SQLite reads, filters, and duplicate handling.");
} finally {
  await client.close();
  await server.close();
  store.close();
  rmSync(dir, { recursive: true, force: true });
}
