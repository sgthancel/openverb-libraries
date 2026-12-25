import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ArtifactStore } from "@openverb/artifacts";
import { summarizeWorkflow } from "@openverb/workflow-report";
import { createWorkflowRuntime, runWorkflow } from "@openverb/workflows";
import { compareWorkflowSummaries } from "@openverb/workflow-diff";

const schema = { type: "object", properties: { value: { type: "string" } },
                 required: ["value"], additionalProperties: false };
const verbs = ["read", "write"].map(name => ({
  id: "record." + name, version: "0.1.0", summary: name, inputSchema: schema,
  outputSchema: schema, effects: name === "write" ? ["record.write"] : [],
  visibility: "public", handler: name,
}));
const action = verb => ({ verb, params: { value: "private-fixture" } });
let writes = 0;
async function run(allowWrite) {
  const runtime = createWorkflowRuntime({
    verbs,
    policy: async verb => allowWrite || verb.id !== "record.write"
      ? { decision: "allow", reasons: [] }
      : { decision: "deny", code: "READ_ONLY", message: "Fixture policy denied the write.", reasons: [] },
    handlers: {
      read: async (_context, args) => args,
      write: async (_context, args) => { writes++; return args; },
    },
  });
  return summarizeWorkflow(await runWorkflow({
    runtime, actor: { id: "reviewer", type: "user" }, context: { tenantId: "fixture" },
    document: { version: "1.0", permissions: ["record.write"], actions: [
      action("record.read"), action("record.write"), action("record.read"),
    ] },
  }));
}

const root = await mkdtemp(join(tmpdir(), "openverb-workflow-diff-"));
try {
  const baseline = await run(true);
  const candidate = await run(false);
  assert.equal(compareWorkflowSummaries(baseline, await run(true)).comparison, "unchanged");
  const store = new ArtifactStore(root);
  const refs = await Promise.all([baseline, candidate].map(summary =>
    store.put(Buffer.from(JSON.stringify(summary)), { mediaType: "application/json" }),
  ));
  const reopened = new ArtifactStore(root);
  const [savedBaseline, savedCandidate] = await Promise.all(refs.map(async ref =>
    JSON.parse(await reopened.read(JSON.parse(JSON.stringify(ref)))),
  ));
  const diff = compareWorkflowSummaries(savedBaseline, savedCandidate);
  assert.equal(diff.comparison, "changed");
  assert.deepEqual(diff.changes.map(change => [change.step, change.after.status]), [[2, "denied"], [3, "not_run"]]);
  assert.equal(diff.changes[0].after.receiptId, candidate.steps[1].receiptId);
  assert.equal(writes, 2);
  assert.doesNotMatch(JSON.stringify(diff), /private-fixture/);
  console.log("Compared stored reports: step 2 was denied, step 3 did not run, and the denial receipt is available.");
} finally {
  await rm(root, { recursive: true, force: true });
}
