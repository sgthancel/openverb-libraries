import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { createRuntime } from "@openverb/runtime";
import { ApprovalStore } from "@openverb/approvals";
import { NotificationOutbox, createNotificationReceiptHook } from "@openverb/notifications";

const schema = { type: "object", properties: { value: { type: "string" } }, required: ["value"], additionalProperties: false };
const verb = { id: "record.write", version: "0.1.0", summary: "Write a record.", inputSchema: schema, outputSchema: schema,
  effects: ["record.write"], visibility: "public", handler: "write" };
const request = (tenantId = "demo", actorId = "alice", value = "private-value") => ({
  verbId: verb.id, actor: { id: actorId, type: "user" }, context: { tenantId }, args: { value },
});
const root = mkdtempSync(join(tmpdir(), "openverb-notifications-"));
const path = join(root, "outbox.sqlite");
const delivered = [];
let fail = true;
let gate;
let entered;
const channels = {
  inbox: async (delivery) => {
    delivered.push(structuredClone(delivery));
    if (gate) { entered(); await gate; }
  },
  email: async (delivery) => {
    if (fail) throw new Error("private transport detail");
    delivered.push(structuredClone(delivery));
  },
};
const routes = [
  { id: "demo-inbox", tenantId: "demo", channelId: "inbox",
    kinds: ["execution.ok", "execution.denied", "approval.pending", "approval.approved"] },
  { id: "demo-email", tenantId: "demo", channelId: "email", kinds: ["execution.error", "approval.denied"], verbId: verb.id },
  { id: "other-inbox", tenantId: "other", channelId: "inbox", kinds: ["execution.ok"] },
];
let first = new NotificationOutbox({ path, routes, channels });
let second = new NotificationOutbox({ path, routes, channels });
try {
  const hookErrors = [];
  const hook = createNotificationReceiptHook({ outbox: first, onError: (error) => hookErrors.push(error) });
  const runtime = () => createRuntime({ verbs: [verb], policy: async (_verb, actor) => actor.id === "denied"
    ? { decision: "deny", reasons: ["private decision"], code: "blocked", message: "Denied." }
    : { decision: "allow", reasons: [] },
    handlers: { write: async (_context, args) => {
      if (args.value === "fail") throw new Error("private error");
      return args;
    } }, onReceipt: hook,
  });
  const ok = await runtime().execute(request());
  assert.equal(ok.ok, true);
  assert.equal(first.list({ status: "queued" }).length, 1);
  assert.equal(second.enqueueReceipt(ok.receipt)[0].created, false);
  await runtime().execute(request("other"));
  await runtime().execute(request("demo", "denied"));
  await runtime().execute(request("demo", "alice", "fail"));
  const approvals = new ApprovalStore({ authorizeReviewer: async () => true });
  const pending = approvals.request({ verb, request: request() });
  assert.equal(first.enqueueApproval(pending)[0].created, true);
  assert.equal(second.enqueueApproval(pending)[0].created, false);
  const approved = await approvals.decide(pending.id, {
    reviewer: { id: "reviewer", type: "user" }, decision: "approve", reason: "private reason",
  });
  assert.equal(first.enqueueApproval(approved)[0].created, true);
  assert.equal(first.list({ status: "queued" }).length, 6);
  assert.deepEqual(hookErrors, []);
  assert.equal(JSON.stringify(first.list()).includes("private"), false);
  assert.equal(JSON.stringify(first.list()).includes("reviewer"), false);

  first.close(); first = null;
  second.close(); second = null;
  first = new NotificationOutbox({ path, routes, channels });
  second = new NotificationOutbox({ path, routes, channels });
  let release;
  gate = new Promise((resolve) => { release = resolve; });
  const started = new Promise((resolve) => { entered = resolve; });
  const running = first.drain({ limit: 6 });
  await started;
  await assert.rejects(first.drain(), /idle/);
  const active = first.list({ status: "delivering" });
  assert.equal(active.length, 1);
  assert.throws(() => first.close(), /active/);
  const concurrent = second.drain({ limit: 6 });
  gate = null;
  release();
  await Promise.all([running, concurrent]);
  assert.equal(first.list({ status: "delivered" }).length, 5);
  const failed = first.list({ status: "failed" });
  assert.equal(failed.length, 1);
  assert.equal(failed[0].failure, "DELIVERY_FAILED");
  assert.equal(failed[0].attempts, 1);
  assert.equal(new Set(delivered.map((item) => item.id)).size, 5);

  fail = false;
  assert.equal(first.retry(failed[0].id).status, "queued");
  const retried = await second.drain();
  assert.equal(retried[0].id, failed[0].id);
  assert.equal(retried[0].attempts, 2);
  assert.equal(retried[0].status, "delivered");
  assert.equal(first.enqueueReceipt(ok.receipt)[0].created, false);
  assert.throws(() => first.retry(retried[0].id), /not failed/);
  assert.throws(() => first.enqueueReceipt({ ...ok.receipt, actorId: "different" }), /different delivery/);
  assert.equal(first.list({ status: "queued" }).length, 0);
  assert.equal(first.list({ status: "delivered" }).length, 6);
  assert.equal(delivered.length, 6);

  // A tenant with no configured routes cannot cause delivery.
  assert.deepEqual(first.enqueueReceipt({ ...ok.receipt, tenantId: "unknown" }), []);

  // Recover an interrupted delivery without silently delivering it again.
  const interrupted = first.enqueueReceipt({ ...ok.receipt, executionId: "interrupted" })[0].id;
  const db = new DatabaseSync(path);
  db.prepare("UPDATE openverb_notifications SET status='delivering',owner='old-worker',attempts=1 WHERE id=?").run(interrupted);
  db.close();
  assert.deepEqual(await second.drain(), []);
  assert.throws(() => second.recoverInterrupted(interrupted, "wrong-worker"), /ownership/);
  assert.equal(second.recoverInterrupted(interrupted, "old-worker").failure, "DELIVERY_INTERRUPTED");
  second.retry(interrupted);
  const recovered = (await first.drain())[0];
  assert.equal(recovered.id, interrupted);
  assert.equal(recovered.attempts, 2);
  assert.equal(recovered.status, "delivered");

  // A failing local outbox must not replace the runtime result.
  const failures = [];
  const closed = new NotificationOutbox({ path: ":memory:", routes, channels });
  const protectedHook = createNotificationReceiptHook({ outbox: closed, onError: (error) => { failures.push(error); throw new Error("observer"); } });
  closed.close();
  const protectedRuntime = createRuntime({ verbs: [verb], policy: async () => ({ decision: "allow", reasons: [] }),
    handlers: { write: async (_context, args) => args }, onReceipt: protectedHook });
  assert.equal((await protectedRuntime.execute(request())).ok, true);
  assert.equal(failures.length, 1);
} finally {
  if (first) first.close();
  if (second) second.close();
  rmSync(root, { recursive: true, force: true });
}
console.log("Notifications installed-package demo passed.");
