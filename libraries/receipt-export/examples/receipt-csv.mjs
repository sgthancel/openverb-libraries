import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createWorkflowRuntime, runWorkflow } from "@openverb/workflows";
import { ReceiptStore } from "@openverb/receipt-store";
import { ArtifactStore } from "@openverb/artifacts";
import { exportReceiptsCsv } from "@openverb/receipt-export";

const root = await mkdtemp(join(tmpdir(), "openverb-receipt-export-"));
let receipts;
try {
  receipts = new ReceiptStore(join(root, "receipts.sqlite"));
  const schema = { type: "object", additionalProperties: false };
  const verbs = ["read", "update"].map(name => ({
    id: "order." + name, version: "0.1.0", summary: name, inputSchema: schema, outputSchema: schema,
    effects: name === "update" ? ["order.update"] : [], visibility: "public", handler: name,
  }));
  const runtime = createWorkflowRuntime({
    verbs,
    handlers: { read: async () => ({}) },
    policy: async verb => verb.effects.length
      ? { decision: "deny", code: "READ_ONLY", message: "Private fixture reason.", reasons: [] }
      : { decision: "allow", reasons: [] },
  });
  const report = await runWorkflow({
    runtime, actor: { id: "private-operator", type: "user" }, context: { tenantId: "private-shop" },
    document: { version: "1.0", permissions: ["order.update"],
                actions: [{ verb: "order.read" }, { verb: "order.update" }] },
  });
  assert.equal(report.status, "denied");
  for (const { receipt } of report.steps) receipts.record(receipt);
  const selected = receipts.list({ tenantId: "private-shop" });
  assert.equal(selected.length, 2);
  const csv = exportReceiptsCsv(selected);
  assert.match(csv, /"order.read".*"ok"/);
  assert.match(csv, /"order.update".*"denied"/);
  assert.doesNotMatch(csv, /private/i);
  const directory = join(root, "artifacts");
  const reference = await new ArtifactStore(directory).put(Buffer.from(csv), { mediaType: "text/csv" });
  const downloaded = await new ArtifactStore(directory).read(JSON.parse(JSON.stringify(reference)));
  assert.equal(downloaded.toString(), csv);
  console.log("Exported two stored receipts to a CSV artifact: one allowed read and one denied update.");
} finally {
  receipts?.close();
  await rm(root, { recursive: true, force: true });
}
