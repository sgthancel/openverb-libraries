import assert from "node:assert/strict";
import { createRuntime } from "@openverb/runtime";
import { EventBus, createEventRuntime } from "@openverb/events";

const schema = { type: "object", properties: { id: { type: "string" } }, required: ["id"], additionalProperties: false };
const verbs = [
  { id: "record.write", version: "0.1.0", summary: "Write a record.", inputSchema: schema, outputSchema: schema,
    effects: ["record.write"], visibility: "public", handler: "write" },
  { id: "record.fail", version: "0.1.0", summary: "Fail a record.", inputSchema: schema, outputSchema: schema,
    effects: [], visibility: "public", handler: "fail" },
];
const receipts = [];
let writes = 0;
const config = { verbs, policy: async (_verb, actor) => actor.id === "denied"
  ? { decision: "deny", reasons: ["denied"], code: "blocked", message: "Rejected." }
  : { decision: "allow", reasons: [] },
  handlers: {
    write: async (context, args) => {
      writes++;
      context.emitEvent({ type: "record.created", data: { id: args.id, nested: { value: 1 } } });
      context.emitEvent({ type: "record.updated", data: { id: args.id } });
      return args;
    },
    fail: async () => { throw new Error("Failure"); },
  },
  onReceipt: (receipt) => receipts.push(receipt),
};
const runtimeFactory = () => createRuntime(config);
const bus = new EventBus();
const all = [];
const tenant = [];
const mutations = [];
const denied = [];
const reports = [];
const reportsRuntime = createEventRuntime({ runtimeFactory, bus, onDispatch: (report) => reports.push(report) });
bus.subscribe({ types: ["*"] }, async ({ event, receipt }) => {
  assert.equal("data" in event, false);
  assert.equal(event.executionId, receipt.executionId);
  all.push(event.type);
});
bus.subscribe({ types: ["record.*"], tenantId: "demo", verbId: "record.write", status: "ok", includeData: true },
  ({ event, receipt }) => {
    tenant.push({ type: event.type, id: event.data.id });
    event.data.id = "changed";
    receipt.tenantId = "changed";
  });
bus.subscribe({ types: ["record.created", "record.*"], includeData: true }, ({ event }) => {
  mutations.push(event.data.id);
});
bus.subscribe({ types: ["policy.denied"], status: "denied" }, ({ receipt }) => denied.push(receipt.tenantId));
const faulty = bus.subscribe({ types: ["record.created"] }, async () => { throw new Error("subscriber offline"); });
const removed = bus.subscribe({ types: ["*"] }, () => { throw new Error("unsubscribed"); });
assert.equal(removed.unsubscribe(), true);
assert.equal(removed.unsubscribe(), false);

const request = (id, tenantId = "demo", actorId = "alice", verbId = "record.write") => ({
  verbId, args: { id }, actor: { id: actorId, type: "user" }, context: { tenantId },
});
const successful = await reportsRuntime.execute(request("one"));
assert.equal(successful.ok, true);
assert.deepEqual(all, ["policy.allowed", "record.created", "record.updated"]);
assert.deepEqual(tenant, [{ type: "record.created", id: "one" }, { type: "record.updated", id: "one" }]);
assert.deepEqual(mutations, ["one", "one"]);
assert.equal(successful.events[1].data.id, "one");
assert.equal(reports[0].failures[0].subscriptionId, faulty.id);
assert.equal(reports[0].delivered, 7);
assert.equal(reports[0].eventCount, 3);

faulty.unsubscribe();
await reportsRuntime.execute(request("two", "other"));
assert.equal(tenant.length, 2);
assert.equal((await reportsRuntime.execute(request("three", "demo", "denied"))).denied, true);
assert.equal((await reportsRuntime.execute(request("four", "demo", "alice", "record.fail"))).ok, false);
assert.deepEqual(denied, ["demo"]);
assert.ok(all.includes("handler.error"));
assert.equal(writes, 2);
assert.equal(receipts.length, 4);
assert.equal(reports.length, 4);

const before = all.length;
await assert.rejects(bus.publishExecution({ ...successful, events: [
  successful.events[0], { ...successful.events[1], executionId: "other" },
] }), /belonging/);
assert.equal(all.length, before);
assert.throws(() => bus.subscribe({ types: ["record*"] }, () => {}), /patterns/);

const errors = [];
const malformed = { ok: true, receipt: null, events: [] };
const wrapped = createEventRuntime({ runtimeFactory: () => ({ introspect: () => [], execute: async () => malformed }), bus,
  onDispatch: (report) => { errors.push(report); throw new Error("observer unavailable"); } });
assert.equal(await wrapped.execute({}), malformed);
assert.equal(errors[0].error, "INVALID_EXECUTION_EVENTS");
const originalError = new Error("runtime unavailable");
const throwing = createEventRuntime({ runtimeFactory: () => ({ introspect: () => [], execute: () => { throw originalError; } }), bus });
await assert.rejects(throwing.execute({}), (error) => error === originalError);

const parallel = await Promise.all([reportsRuntime.execute(request("five")), reportsRuntime.execute(request("six"))]);
assert.notEqual(parallel[0].receipt.executionId, parallel[1].receipt.executionId);
assert.equal(writes, 4);
assert.equal(receipts.length, 6);
assert.equal(new Set(receipts.map((receipt) => receipt.executionId)).size, 6);
assert.equal(reports.reduce((sum, report) => sum + report.eventCount, 0), 15);
console.log("Events installed-package demo passed.");
