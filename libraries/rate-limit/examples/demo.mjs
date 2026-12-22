import assert from "node:assert/strict";
import { createRuntime } from "@openverb/runtime";
import { createPolicyEngine } from "@openverb/policy";
import { RateLimiter, createRateLimitPolicy } from "@openverb/rate-limit";

const verb = {
  id: "record.write", version: "0.1.0", summary: "Write a record.",
  inputSchema: { type: "object", properties: { value: { type: "string" } },
    required: ["value"], additionalProperties: false },
  outputSchema: { type: "object", properties: { value: { type: "string" } },
    required: ["value"], additionalProperties: false },
  effects: ["record.write"], visibility: "public", handler: "records/write",
  policy: { rolesAllowed: ["editor"] },
};
const read = { ...verb, id: "record.read", handler: "records/read", effects: [] };
const actor = { id: "alice", type: "user", roles: ["editor"] };
let now = 1_000;
const limiter = new RateLimiter({ clock: () => now, rules: [
  { id: "tenant", scope: "tenant", limit: 3, windowMs: 100, verbIds: [verb.id] },
  { id: "actor", scope: "tenant-actor", limit: 2, windowMs: 100, verbIds: [verb.id] },
] });
const base = createPolicyEngine({ tiers: [{ id: "editor", allow: { verbs: [verb.id, read.id] } }] });
let writes = 0;
const receipts = [];
const runtime = createRuntime({ verbs: [verb, read], policy: createRateLimitPolicy({ policy: base, limiter }),
  handlers: {
    "records/write": async (_context, args) => {
      writes++;
      if (args.value === "fail") throw new Error("Storage failed.");
      return args;
    },
    "records/read": async (_context, args) => args,
  }, onReceipt: (receipt) => receipts.push(receipt),
});
const request = (identity = actor, tenantId = "demo", value = "value", verbId = verb.id) =>
  ({ verbId, args: { value }, actor: identity, context: { tenantId, planId: "editor" } });
assert.equal((await runtime.execute(request({ ...actor, roles: ["viewer"] }))).reason.code, "role_denied");
const attempts = await Promise.all(Array.from({ length: 5 }, () => runtime.execute(request())));
assert.equal(attempts.filter((result) => result.ok).length, 2);
assert.equal(attempts.filter((result) => result.reason?.code === "RATE_LIMIT_EXCEEDED").length, 3);
assert.equal(writes, 2);
assert.equal((await runtime.execute(request({ ...actor, id: "bob" }))).ok, true);
assert.equal((await runtime.execute(request({ ...actor, id: "bob" }))).reason.code, "RATE_LIMIT_EXCEEDED");
assert.equal((await runtime.execute(request(actor, "another"))).ok, true);
assert.equal((await runtime.execute(request(actor, "demo", "read", read.id))).ok, true);
now += 100;
assert.equal((await runtime.execute(request(actor, "demo", "fail"))).ok, false);
assert.equal((await runtime.execute(request())).ok, true);
assert.equal((await runtime.execute(request())).reason.code, "RATE_LIMIT_EXCEEDED");
assert.equal(receipts.length, 13);
assert.equal(writes, 6);

const direct = new RateLimiter({ clock: () => now, maxBuckets: 2, rules: [
  { id: "one", scope: "tenant-actor", limit: 1, windowMs: 100 },
  { id: "two", scope: "tenant", limit: 2, windowMs: 200 },
] });
const consume = (identity = actor, tenantId = "demo") =>
  direct.consume({ verb, actor: identity, context: { tenantId } });
assert.deepEqual(consume().limits.map((limit) => limit.remaining), [0, 1]);
assert.equal(consume().retryAfterMs, 100);
assert.equal(consume({ ...actor, id: "bob" }).code, "RATE_LIMIT_CAPACITY");
now -= 50;
assert.equal(consume().retryAfterMs, 100);
now += 150;
assert.equal(consume().allowed, true);
assert.equal(consume().retryAfterMs, 100);
assert.throws(() => direct.consume({ verb, actor, context: {} }), /tenant ID/);
assert.throws(() => new RateLimiter({ rules: [{ id: "x", scope: "global", limit: 0, windowMs: 1 }] }), /rate rule/i);

const atomic = new RateLimiter({ clock: () => now, rules: [
  { id: "global", scope: "global", limit: 2, windowMs: 100 },
  { id: "actor", scope: "actor", limit: 1, windowMs: 100 },
] });
assert.equal(atomic.consume({ verb, actor }).allowed, true);
assert.equal(atomic.consume({ verb, actor }).allowed, false);
assert.equal(atomic.consume({ verb, actor: { ...actor, id: "bob" } }).allowed, true);
assert.equal(atomic.consume({ verb, actor: { ...actor, id: "carol" } }).allowed, false);
console.log("Rate Limit installed-package demo passed.");
