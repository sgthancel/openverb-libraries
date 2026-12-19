import assert from "node:assert/strict";
import { mkdtemp, rm, rmdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { createWorkflowRuntime } from "@openverb/workflows";
import { WorkflowJobQueue } from "@openverb/job-queue";

const folder = await mkdtemp(join(tmpdir(), "openverb-queue-demo-"));
const path = join(folder, "jobs.sqlite");
const schema = { type: "object", properties: { value: { type: "string" } }, required: ["value"], additionalProperties: false };
const verbs = [{ id: "record.append", version: "0.1.0", summary: "Append a fixture value.", inputSchema: schema,
  outputSchema: schema, effects: ["record.write"], visibility: "public", handler: "append" }];
const editor = { id: "editor", type: "user" };
const viewer = { id: "viewer", type: "user" };
const policy = async (_verb, actor) => actor.id === "editor" ? { decision: "allow", reasons: [] }
  : { decision: "deny", reasons: [], code: "DENIED", message: "Editor required." };
const values = [];
let active = 0;
let peak = 0;
let release;
let entered;
const enteredPromise = new Promise((resolve) => { entered = resolve; });
const runtime = createWorkflowRuntime({ verbs, policy, handlers: {
  append: async (_context, args) => {
    active++;
    peak = Math.max(peak, active);
    try {
      if (args.value === "slow") {
        entered();
        await new Promise((resolve) => { release = resolve; });
      } else {
        await new Promise((resolve) => setTimeout(resolve, 10));
      }
      if (args.value === "fail") throw new Error("Test job failed.");
      values.push(args.value);
      return args;
    } finally {
      active--;
    }
  },
} });
const document = [
  'version: "1.0"',
  'permissions: [record.write]',
  'actions:',
  '  - verb: record.append',
  '    params: {value: "${inputs.value}"}',
  '    returns: appended',
].join("\n");
let now = 1_000;
const options = { path, runtime, clock: () => now, concurrency: 2 };
const spec = (id, value = id, actor = editor) => ({ id, document, inputs: { value }, actor, context: { tenantId: "demo" } });
const callbacks = [];
const errors = [];
const queues = [];
const open = (config = options) => {
  const queue = new WorkflowJobQueue(config);
  queues.push(queue);
  return queue;
};

try {
  const queue = open({ ...options, onJob: (result) => {
    callbacks.push(result);
    if (result.job.id === "high") throw new Error("Notification failed.");
  }, onError: (error) => errors.push(error) });
  queue.enqueue({ ...spec("low"), priority: 0 });
  queue.enqueue({ ...spec("high"), priority: 10 });
  queue.enqueue({ ...spec("future"), notBefore: now + 100 });
  queue.enqueue(spec("cancelled"));
  assert.equal(queue.cancel("cancelled"), true);
  assert.equal(queue.cancel("cancelled"), false);
  assert.throws(() => queue.enqueue(spec("high")), /UNIQUE/);
  assert.throws(() => queue.enqueue({ ...spec("invalid-json"), inputs: { value: undefined } }), /JSON/);
  assert.throws(() => queue.enqueue({ ...spec("map"), inputs: { value: new Map() } }), /JSON/);

  const first = await queue.drain({ limit: 2 });
  assert.deepEqual(first.map((result) => result.job.id), ["high", "low"]);
  assert.ok(first.every((result) => result.stored && result.job.status === "succeeded"));
  assert.equal(peak, 2);
  assert.equal(errors.length, 1);
  assert.equal(callbacks.length, 2);
  assert.equal(first[0].job.report.outputs.appended.value, "high");
  assert.equal(first[0].job.report.steps[0].receipt.status, "ok");
  assert.equal(queue.get("future").status, "queued");
  assert.deepEqual(await queue.drain(), []);

  // Reopening the database preserves completed and pending jobs.
  queue.close();
  const reopened = open();
  assert.equal(reopened.get("high").status, "succeeded");
  assert.equal(reopened.get("cancelled").status, "cancelled");
  now += 100;
  assert.equal((await reopened.drain())[0].job.id, "future");
  assert.equal(reopened.get("future").status, "succeeded");

  reopened.enqueue(spec("denied", "denied", viewer));
  reopened.enqueue(spec("failed", "fail"));
  reopened.enqueue({ ...spec("invalid-ov"), document: "not a document" });
  const failures = await reopened.drain();
  assert.equal(failures.length, 3);
  assert.equal(reopened.get("denied").status, "denied");
  assert.equal(reopened.get("denied").report.steps[0].receipt.status, "denied");
  assert.equal(reopened.get("failed").status, "failed");
  assert.equal(reopened.get("failed").report.steps[0].receipt.status, "error");
  assert.equal(reopened.get("invalid-ov").status, "failed");
  assert.match(reopened.get("invalid-ov").error, /Invalid .ov/);
  assert.deepEqual(await reopened.drain(), []);
  assert.ok(!values.includes("denied") && !values.includes("fail"));

  const other = open({ ...options, concurrency: 1 });
  for (let i = 0; i < 6; i++) reopened.enqueue(spec("shared-" + i));
  const shared = (await Promise.all([reopened.drain(), other.drain()])).flat();
  assert.equal(shared.length, 6);
  assert.equal(new Set(shared.map((result) => result.job.id)).size, 6);
  assert.ok(shared.every((result) => result.stored && result.job.status === "succeeded"));
  assert.equal(values.filter((value) => value.startsWith("shared-")).length, 6);

  reopened.enqueue(spec("slow", "slow"));
  const running = reopened.drain();
  await enteredPromise;
  assert.equal(reopened.get("slow").status, "running");
  assert.equal(other.cancel("slow"), false);
  await assert.rejects(reopened.drain(), /already running/);
  assert.throws(() => reopened.close(), /active jobs/);
  assert.throws(() => reopened.markInterrupted("slow", reopened.workerId), /active local worker/);
  release();
  assert.equal((await running)[0].job.status, "succeeded");

  // Simulate a worker process that exited after its atomic claim.
  reopened.enqueue(spec("abandoned"));
  const fixture = new DatabaseSync(path);
  try {
    fixture.prepare("UPDATE openverb_jobs SET status='running', workerId='stopped-worker', startedAt=? WHERE id=?")
      .run(now, "abandoned");
  } finally {
    fixture.close();
  }
  assert.deepEqual(await other.drain(), []);
  assert.equal(other.markInterrupted("abandoned", "wrong-worker"), false);
  assert.equal(other.markInterrupted("abandoned", "stopped-worker"), true);
  assert.equal(other.get("abandoned").status, "interrupted");
  assert.deepEqual(await other.drain(), []);
  assert.ok(!values.includes("abandoned"));

  other.enqueue(spec("persist-failure"));
  const failingDb = new DatabaseSync(path);
  try {
    failingDb.exec("CREATE TRIGGER fail_completion BEFORE UPDATE OF status ON openverb_jobs WHEN OLD.id = 'persist-failure' AND NEW.status = 'succeeded' BEGIN SELECT RAISE(ABORT, 'test persistence failure'); END");
    const unrecorded = (await other.drain())[0];
    assert.equal(unrecorded.stored, false);
    assert.equal(unrecorded.job.status, "succeeded");
    assert.equal(other.get("persist-failure").status, "running");
    assert.deepEqual(await other.drain(), []);
    assert.equal(values.filter((value) => value === "persist-failure").length, 1);
    assert.equal(other.markInterrupted("persist-failure", other.workerId), true);
  } finally {
    failingDb.exec("DROP TRIGGER fail_completion");
    failingDb.close();
  }

  const refreshed = open({ path, clock: () => now, resolveExecution: async (job) => {
    assert.equal(job.id, "refresh");
    return { runtime, actor: editor, context: { tenantId: "current-tenant" } };
  } });
  refreshed.enqueue(spec("refresh", "refresh", viewer));
  const refreshedResult = (await refreshed.drain())[0];
  assert.equal(refreshedResult.job.status, "succeeded");
  assert.equal(refreshedResult.job.report.steps[0].receipt.tenantId, "current-tenant");

  let resolvePolled;
  const polled = new Promise((resolve) => { resolvePolled = resolve; });
  const automatic = open({ ...options, onJob: (result) => { automatic.stop(); resolvePolled(result); } });
  automatic.enqueue(spec("auto"));
  automatic.start({ pollMs: 10 });
  assert.throws(() => automatic.start(), /already running/);
  let timeout;
  try {
    const result = await Promise.race([polled, new Promise((_, reject) => {
      timeout = setTimeout(() => reject(new Error("Polling timed out.")), 3000);
    })]);
    assert.equal(result.job.status, "succeeded");
  } finally {
    clearTimeout(timeout);
    automatic.stop();
  }
  // The notification executes before the drain promise settles.
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(automatic.get("auto").status, "succeeded");
  assert.equal(automatic.list({ status: "interrupted" }).length, 2);
  console.log("Verified durable jobs, priority, delayed execution, bounded and shared-worker claims, failure handling, policies, receipts, interruption recovery, and polling.");
} finally {
  for (const queue of queues) {
    queue.stop();
    queue.close();
  }
  for (const file of [path, path + "-wal", path + "-shm"]) await rm(file, { force: true });
  await rmdir(folder);
}
