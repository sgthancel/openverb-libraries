import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ArtifactStore } from "@openverb/artifacts";
import { readManifestArtifact } from "@openverb/artifact-manifest";
import { ReceiptStore } from "@openverb/receipt-store";
import { createWorkflowRuntime, runWorkflow } from "@openverb/workflows";
import { createWorkflowEvidence } from "@openverb/workflow-evidence";

const root = await mkdtemp(join(tmpdir(), "openverb-workflow-evidence-"));
let receipts;
try {
  const schema = { type: "object", additionalProperties: false };
  const verbs = ["read", "update"].map(name => ({
    id: "order." + name, version: "0.1.0", summary: name, inputSchema: schema, outputSchema: schema,
    effects: name === "update" ? ["order.update"] : [], visibility: "public", handler: name,
  }));
  const tenantId = "fixture-tenant";
  const runtime = createWorkflowRuntime({
    verbs, handlers: { read: async () => ({}) },
    policy: async verb => verb.effects.length
      ? { decision: "deny", code: "READ_ONLY", message: "Fixture reason.", reasons: [] }
      : { decision: "allow", reasons: [] },
  });
  const result = await runWorkflow({
    runtime, actor: { id: "fixture-actor", type: "user" }, context: { tenantId },
    document: { version: "1.0", permissions: ["order.update"], actions: [
      { verb: "order.read" }, { verb: "order.update" }, { verb: "order.read" },
    ] },
  });
  receipts = new ReceiptStore(join(root, "receipts.sqlite"));
  for (const step of result.steps) if (step.receipt) receipts.record(step.receipt);
  receipts.record({ ...result.steps[0].receipt, executionId: "unrelated-receipt" });
  const directory = join(root, "artifacts");
  const manifest = await createWorkflowEvidence({
    result, tenantId, receiptStore: receipts, artifactStore: new ArtifactStore(directory),
  });
  const received = JSON.parse(JSON.stringify(manifest));
  const store = new ArtifactStore(directory);
  const summary = JSON.parse(await readManifestArtifact(store, received, "workflow-summary"));
  const csv = (await readManifestArtifact(store, received, "workflow-receipts")).toString();
  assert.deepEqual(summary.steps.map(step => step.status), ["ok", "denied", "not_run"]);
  for (const step of summary.steps.slice(0, 2)) assert.ok(csv.includes(step.receiptId));
  assert.equal(csv.trimEnd().split("\r\n").length, 3);
  assert.doesNotMatch(csv, /unrelated-receipt|fixture-actor|fixture-tenant/);
  console.log("One manifest handed off the run summary and its two matching receipt rows.");
} finally {
  receipts?.close();
  await rm(root, { recursive: true, force: true });
}
