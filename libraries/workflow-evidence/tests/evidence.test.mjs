import test from "node:test";
import assert from "node:assert/strict";
import { createWorkflowEvidence } from "@openverb/workflow-evidence";

const receipt = { executionId: "receipt-1", verbId: "order.read", verbVersion: "0.1.0",
  timestamp: "2026-01-01T00:00:00.000Z", status: "ok", durationMs: 3, tenantId: "shop", actorId: "private" };
const result = { status: "ok", outputs: { password: "private" },
  steps: [{ index: 0, verbId: receipt.verbId, status: "ok", receipt }] };

test("rejects absent, mismatched or cross-tenant receipts before writing artifacts", async () => {
  for (const row of [null, { ...receipt, tenantId: "elsewhere" }, { ...receipt, status: "error" }]) {
    await assert.rejects(createWorkflowEvidence({ result, tenantId: "shop",
      receiptStore: { get: () => row }, artifactStore: { put: () => assert.fail("Unexpected artifact write") },
    }), /mismatched receipt/);
  }
});

test("rejects a paused workflow and preserves only selected receipt metadata", async () => {
  await assert.rejects(createWorkflowEvidence({ result: { status: "paused" }, tenantId: "shop" }), /finished/);
  const contents = [];
  const manifest = await createWorkflowEvidence({ result, tenantId: "shop",
    receiptStore: { get: id => id === receipt.executionId ? receipt : null },
    artifactStore: { put: async (bytes, { mediaType }) => {
      contents.push(bytes.toString());
      return { id: "69e10914-002d-4eb2-960f-662aef6cfa7a", mediaType, byteLength: bytes.length,
               sha256: "0".repeat(64) };
    } },
  });
  assert.deepEqual(manifest.entries.map(entry => entry.name), ["workflow-summary", "workflow-receipts"]);
  assert.equal(JSON.parse(contents[0]).steps[0].receiptId, "receipt-1");
  assert.match(contents[1], /"receipt-1"/);
  assert.doesNotMatch(contents.join(""), /private|password|shop/);
});
