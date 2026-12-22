import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { createWorkflowRuntime } from "@openverb/workflows";
import { CheckpointStore } from "@openverb/checkpoints";

const schema = { type: "object", properties: { value: { type: "string" } }, required: ["value"], additionalProperties: false };
const verb = { id: "record.write", version: "0.1.0", summary: "Write a record.", inputSchema: schema,
  outputSchema: schema, effects: ["record.write"], visibility: "public", handler: "write" };
const document = { version: "1.0", permissions: ["record.write"], actions: [
  { verb: verb.id, params: { value: "${inputs.value}" }, returns: "first" },
  { verb: verb.id, condition: "false", params: { value: "skipped" } },
  { verb: verb.id, params: { value: "${first.value}" }, returns: "second" },
  { verb: verb.id, params: { value: "${step_returns.second.value}" }, returns: "third" },
] };
const writes = [];
let allowed = true;
let gate;
let entered;
const runtime = createWorkflowRuntime({ verbs: [verb], policy: async () => allowed
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", reasons: ["denied"], code: "blocked", message: "Blocked." },
  handlers: { write: async (_context, args) => {
    writes.push(args.value);
    if (gate) { entered(); await gate; }
    return args;
  } },
});
const root = mkdtempSync(join(tmpdir(), "openverb-checkpoints-"));
const path = join(root, "checkpoints.sqlite");
const options = { id: "workflow", document, runtime, actor: { id: "alice", type: "user" },
  context: { tenantId: "demo" }, inputs: { value: "one" }, authorize: async () => true };
let first = new CheckpointStore(path);
let second = new CheckpointStore(path);
try {
  assert.deepEqual(await first.run({ ...options, maxNewActions: 0 }), { status: "paused", completedActions: 0 });
  assert.deepEqual(await first.run({ ...options, maxNewActions: 1 }), { status: "paused", completedActions: 1 });
  assert.deepEqual(writes, ["one"]);
  assert.equal((await second.run({ ...options, inputs: { value: "changed" } })).status, "conflict");
  assert.equal((await second.run({ ...options, authorize: async () => false })).status, "unauthorized");
  first.close(); first = null;
  second.close(); second = null;
  first = new CheckpointStore(path);
  second = new CheckpointStore(path);

  let release;
  const started = new Promise((resolve) => { entered = resolve; });
  gate = new Promise((resolve) => { release = resolve; });
  const pending = first.run({ ...options, maxNewActions: 1 });
  await started;
  assert.equal((await second.run(options)).status, "in_progress");
  assert.throws(() => first.close(), /active/);
  release();
  assert.deepEqual(await pending, { status: "paused", completedActions: 2 });
  gate = null;
  const finished = await second.run(options);
  assert.equal(finished.status, "finished");
  assert.equal(finished.report.status, "ok");
  assert.deepEqual(finished.report.steps.map((step) => step.status), ["ok", "skipped", "ok", "ok"]);
  assert.deepEqual(finished.report.outputs.third, { value: "one" });
  assert.equal(new Set(finished.report.steps.filter((step) => step.receipt).map((step) => step.receipt.executionId)).size, 3);
  assert.deepEqual(writes, ["one", "one", "one"]);
  assert.deepEqual(await first.run(options), finished);
  assert.equal(writes.length, 3);

  allowed = false;
  const denied = await first.run({ ...options, id: "denied" });
  assert.equal(denied.report.status, "denied");
  assert.equal(denied.report.steps[0].receipt.status, "denied");
  assert.equal(writes.length, 3);
  allowed = true;

  const broken = { introspect: () => [verb], execute: async () => { throw new Error("Network failure"); } };
  const uncertainOptions = { ...options, id: "uncertain", runtime: broken };
  assert.deepEqual(await first.run(uncertainOptions), { status: "uncertain", completedActions: 0 });
  assert.equal((await second.run(uncertainOptions)).status, "uncertain");

  // Simulate a previous owner stopping between actions, with no unresolved claim.
  const recovery = { ...options, id: "recover" };
  assert.equal((await first.run({ ...recovery, maxNewActions: 1 })).status, "paused");
  const db = new DatabaseSync(path);
  db.prepare("UPDATE openverb_checkpoints SET status='running',owner='stopped-worker' WHERE id='recover'").run();
  db.close();
  assert.equal((await second.run(recovery)).status, "in_progress");
  assert.deepEqual(second.recoverInterrupted("recover"), { status: "idle", completedActions: 1 });
  assert.equal((await second.run(recovery)).report.status, "ok");
  assert.equal(writes.length, 6);

  // A crashed worker holding an unfinished action is never automatically retried.
  const abandoned = { ...options, id: "abandoned" };
  assert.equal((await first.run({ ...abandoned, maxNewActions: 0 })).status, "paused");
  const db2 = new DatabaseSync(path);
  db2.prepare("UPDATE openverb_checkpoints SET status='running',owner='stopped-worker' WHERE id='abandoned'").run();
  db2.prepare("INSERT INTO openverb_checkpoint_actions(runId,sequence,fingerprint) VALUES ('abandoned',0,'claimed')").run();
  db2.close();
  assert.deepEqual(second.recoverInterrupted("abandoned"), { status: "uncertain", completedActions: 0 });
  assert.equal((await second.run(abandoned)).status, "uncertain");
  assert.equal(writes.length, 6);
} finally {
  if (first) first.close();
  if (second) second.close();
  rmSync(root, { recursive: true, force: true });
}
console.log("Checkpoints installed-package demo passed.");
