import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ArtifactStore } from "@openverb/artifacts";
import { createArtifactBundle } from "@openverb/artifact-bundle";
import { unzipSync } from "fflate";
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
  const archive = await createArtifactBundle({
    manifest: JSON.parse(JSON.stringify(manifest)), store: new ArtifactStore(directory),
  });
  // The recipient has only the ZIP. Remove the source directory before opening it.
  await rm(directory, { recursive: true });
  const files = unzipSync(archive);
  assert.deepEqual(Object.keys(files).sort(), [
    "files/artifact-workflow-receipts.csv", "files/artifact-workflow-summary.json", "manifest.json",
  ]);
  const index = JSON.parse(Buffer.from(files["manifest.json"]));
  const contents = name => Buffer.from(files[index.entries.find(entry => entry.name === name).path]).toString();
  const summary = JSON.parse(contents("workflow-summary"));
  const csv = contents("workflow-receipts");
  assert.deepEqual(summary.steps.map(step => step.status), ["ok", "denied", "not_run"]);
  for (const step of summary.steps.slice(0, 2)) assert.ok(csv.includes(step.receiptId));
  assert.equal(csv.trimEnd().split("\r\n").length, 3);
  assert.doesNotMatch(csv, /unrelated-receipt|fixture-actor|fixture-tenant/);
  console.log("The ZIP alone opened the workflow summary and its two matching receipt rows.");
} finally {
  receipts?.close();
  await rm(root, { recursive: true, force: true });
}
