import assert from "node:assert/strict";
import { createWorkflowRuntime } from "@openverb/workflows";
import { WorkflowScheduler } from "@openverb/scheduler";

const valueSchema = { type: "object", properties: { value: { type: "string" } }, required: ["value"], additionalProperties: false };
const verbs = [
  { id: "record.append", version: "0.1.0", summary: "Append a test record.", inputSchema: valueSchema, outputSchema: valueSchema,
    effects: ["record.write"], visibility: "public", handler: "append" },
  { id: "record.fail", version: "0.1.0", summary: "Fail a test action.", inputSchema: { type: "object", properties: {}, additionalProperties: false },
    outputSchema: {}, effects: [], visibility: "public", handler: "fail" },
];
const editor = { id: "editor", type: "user" };
const viewer = { id: "viewer", type: "user" };
const values = [];
const policy = async (verb, actor) => !verb.effects.length || actor.id === "editor"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", reasons: [], code: "EDIT_DENIED", message: "Editor required." };
const runtime = createWorkflowRuntime({ verbs, policy, handlers: {
  append: async (_context, args) => { values.push(args.value); return args; },
  fail: async () => { throw new Error("Test workflow failure."); },
} });
const start = Date.parse("2026-12-19T00:00:00Z");
let now = start;
const notified = [];
const notificationErrors = [];
const scheduler = new WorkflowScheduler({ runtime, clock: () => now,
  onRun: (run) => { notified.push(run); if (run.scheduleId === "once") throw new Error("Notification failed."); },
  onError: (error) => notificationErrors.push(error),
});
const document = [
  'version: "1.0"',
  'permissions: [record.write]',
  'actions:',
  '  - verb: record.append',
  '    params: {value: "${inputs.value}"}',
  '    returns: appended',
].join("\n");
const spec = (id, timing, value = id, actor = editor) => ({ id, timing, document, inputs: { value }, actor, context: { tenantId: "demo" } });
const once = scheduler.schedule(spec("once", { type: "once", at: start + 100 }));
scheduler.schedule(spec("interval", { type: "interval", everyMs: 100 }));
scheduler.schedule(spec("cron", { type: "cron", expression: "*/5 * * * * *", timeZone: "UTC" }));
scheduler.schedule(spec("new-york", { type: "cron", expression: "0 9 * * *", timeZone: "America/New_York" }));
assert.equal(scheduler.get("new-york").nextAt, Date.parse("2026-12-19T14:00:00Z"));
assert.equal(scheduler.get("cron").nextAt, start + 5000);
once.workflow.inputs.value = "mutated";
assert.equal(scheduler.get("once").workflow.inputs.value, "once");
assert.throws(() => scheduler.schedule(spec("once", { type: "once", at: start })), /unique/);
assert.throws(() => scheduler.schedule(spec("bad-interval", { type: "interval", everyMs: 0 })), /positive/);
assert.throws(() => scheduler.schedule(spec("bad-cron", { type: "cron", expression: "wrong" })), /cron/);
assert.throws(() => scheduler.schedule(spec("bad-zone", { type: "cron", expression: "0 9 * * *", timeZone: "Not/AZone" })));

now += 99;
assert.deepEqual(await scheduler.runDue(), []);
now += 1;
const first = await scheduler.runDue();
assert.deepEqual(first.map((run) => run.scheduleId), ["once", "interval"]);
assert.ok(first.every((run) => run.status === "ok" && run.report.steps[0].receipt.status === "ok"));
assert.equal(new Set(first.map((run) => run.report.steps[0].receipt.executionId)).size, 2);
assert.deepEqual(values, ["once", "interval"]);
assert.equal(notificationErrors.length, 1);
assert.equal(scheduler.get("once").status, "completed");
assert.equal(scheduler.get("interval").nextAt, start + 200);
assert.deepEqual(await scheduler.runDue(), []);
now = start + 450;
const coalesced = await scheduler.runDue();
assert.equal(coalesced.length, 1);
assert.equal(coalesced[0].scheduledAt, start + 200);
assert.equal(scheduler.get("interval").nextAt, start + 500);
assert.deepEqual(await scheduler.runDue(), []);
assert.equal(scheduler.cancel("interval"), true);
assert.equal(scheduler.cancel("interval"), false);
assert.equal(scheduler.cancel("new-york"), true);
now = start + 5000;
assert.equal((await scheduler.runDue())[0].scheduleId, "cron");
assert.equal(scheduler.get("cron").nextAt, start + 10000);
scheduler.cancel("cron");

scheduler.schedule(spec("denied", { type: "once", at: now }, "denied", viewer));
const denied = (await scheduler.runDue())[0];
assert.equal(denied.status, "denied");
assert.equal(denied.report.steps[0].receipt.status, "denied");
assert.equal(values.includes("denied"), false);
assert.equal(scheduler.get("denied").status, "completed");

scheduler.schedule({ ...spec("failed", { type: "interval", everyMs: 100, startAt: now }),
  document: { version: "1.0", actions: [{ verb: "record.fail" }] } });
const failure = (await scheduler.runDue())[0];
assert.equal(failure.status, "error");
assert.equal(failure.report.steps[0].receipt.status, "error");
assert.equal(scheduler.get("failed").nextAt, now + 100);
assert.deepEqual(await scheduler.runDue(), []);
scheduler.cancel("failed");

scheduler.schedule({ ...spec("invalid", { type: "once", at: now }), document: "invalid document" });
const invalid = (await scheduler.runDue())[0];
assert.equal(invalid.status, "error");
assert.match(invalid.error, /Invalid .ov document/);
assert.equal(invalid.report, null);
assert.ok(notified.length >= 6);

const summer = new WorkflowScheduler({ runtime, clock: () => Date.parse("2026-07-01T00:00:00Z") });
summer.schedule(spec("summer", { type: "cron", expression: "0 9 * * *", timeZone: "America/New_York" }));
assert.equal(summer.get("summer").nextAt, Date.parse("2026-07-01T13:00:00Z"));

const refreshed = new WorkflowScheduler({ clock: () => now, resolveExecution: async ({ schedule, occurrence }) => {
  assert.equal(schedule.id, "refresh");
  assert.equal(occurrence.scheduledAt, now);
  return { runtime, actor: editor, context: { tenantId: "refreshed" } };
} });
refreshed.schedule(spec("refresh", { type: "once", at: now }, "refresh", viewer));
const refreshedRun = (await refreshed.runDue())[0];
assert.equal(refreshedRun.status, "ok");
assert.equal(refreshedRun.report.steps[0].receipt.tenantId, "refreshed");

let release;
let entered;
const enteredPromise = new Promise((resolve) => { entered = resolve; });
const delayedRuntime = createWorkflowRuntime({ verbs, policy, handlers: {
  append: async (_context, args) => {
    entered();
    await new Promise((resolve) => { release = resolve; });
    return args;
  }, fail: async () => { throw new Error("unused"); },
} });
const concurrent = new WorkflowScheduler({ runtime: delayedRuntime, clock: () => now });
concurrent.schedule(spec("slow", { type: "interval", everyMs: 100, startAt: now }));
const running = concurrent.runDue();
await enteredPromise;
await assert.rejects(concurrent.runDue(), /already running/);
assert.equal(concurrent.get("slow").status, "running");
assert.equal(concurrent.cancel("slow"), true);
release();
assert.equal((await running)[0].status, "ok");
assert.equal(concurrent.get("slow").status, "cancelled");
assert.equal(concurrent.get("slow").nextAt, null);

let finishPolling;
const polled = new Promise((resolve) => { finishPolling = resolve; });
const automatic = new WorkflowScheduler({ runtime, onRun: (run) => { automatic.stop(); finishPolling(run); } });
automatic.schedule(spec("automatic", { type: "once", at: Date.now() }));
automatic.start({ pollMs: 10 });
assert.throws(() => automatic.start(), /already running/);
let timeout;
try {
  const result = await Promise.race([polled, new Promise((_, reject) => {
    timeout = setTimeout(() => reject(new Error("Polling test timed out.")), 3000);
  })]);
  assert.equal(result.status, "ok");
  assert.equal(automatic.get("automatic").status, "completed");
} finally {
  clearTimeout(timeout);
  automatic.stop();
}
console.log("Verified one-time, interval and timezone-aware cron workflows, missed-run coalescing, policies, receipts, cancellation, polling, and non-overlapping execution.");
