import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ArtifactStore } from "@openverb/artifacts";
import { CheckpointStore } from "@openverb/checkpoints";
import { createWorkflowRuntime } from "@openverb/workflows";
import { summarizeWorkflow } from "@openverb/workflow-report";

const root = await mkdtemp(join(tmpdir(), "openverb-workflow-report-"));
let store;
try {
  store = new CheckpointStore(join(root, "checkpoints.sqlite"));
  const schema = { type: "object", properties: { value: { type: "string" } },
                   required: ["value"], additionalProperties: false };
  const verbs = ["read", "write"].map(name => ({
    id: "record." + name, version: "0.1.0", summary: name, inputSchema: schema,
    outputSchema: schema, effects: name === "write" ? ["record.write"] : [],
    visibility: "public", handler: name,
  }));
  let reads = 0;
  const runtime = createWorkflowRuntime({
    verbs,
    policy: async verb => verb.id === "record.write"
      ? { decision: "deny", code: "READ_ONLY", message: "Writes are disabled.", reasons: [] }
      : { decision: "allow", reasons: [] },
    handlers: {
      read: async (_context, args) => { reads++; return args; },
      write: async () => { throw new Error("Unexpected write."); },
    },
  });
  const read = { verb: "record.read", params: { value: "sample-private-value" } };
  const options = {
    id: "example", runtime, actor: { type: "service", id: "example" }, context: { tenantId: "example" },
    authorize: async () => true,
    document: { version: "1.0", permissions: ["record.write"], actions: [
      read, { ...read, condition: "false" }, { ...read, verb: "record.write" }, read,
    ] },
  };
  assert.deepEqual(summarizeWorkflow(await store.run({ ...options, maxNewActions: 1 })),
                   { status: "paused", completedActions: 1 });
  const result = await store.run(options);
  const summary = summarizeWorkflow(result);
  assert.equal(summary.status, "denied");
  assert.equal(summary.stoppedAt.step, 3);
  assert.deepEqual(summary.steps.map(step => step.status), ["ok", "skipped", "denied", "not_run"]);
  assert.equal(summary.steps[0].receiptId, result.report.steps[0].receipt.executionId);
  assert.equal(reads, 1);
  const directory = join(root, "artifacts");
  const json = JSON.stringify(summary);
  assert.doesNotMatch(json, /sample-private-value/);
  const ref = await new ArtifactStore(directory).put(Buffer.from(json), { mediaType: "application/json" });
  const contents = await new ArtifactStore(directory).read(JSON.parse(JSON.stringify(ref)));
  assert.deepEqual(JSON.parse(contents), summary);
  console.log("Checkpoint resumed, reporting the denied write, original receipt, skipped step, and unrun step.");
} finally {
  store?.close();
  await rm(root, { recursive: true, force: true });
}
