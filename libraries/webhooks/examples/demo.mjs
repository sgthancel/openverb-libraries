import assert from "node:assert/strict";
import { Webhook } from "standardwebhooks";
import { createWorkflowRuntime } from "@openverb/workflows";
import { createStandardWebhookVerifier, MemoryWebhookStore, createWebhookRouter, createWebhookHandler } from "@openverb/webhooks";

const secret = (byte) => "whsec_" + Buffer.alloc(32, byte).toString("base64");
const oldSecret = secret(1);
const newSecret = secret(2);
const deniedSecret = secret(3);
const signer = new Webhook(oldSecret);
const verifier = createStandardWebhookVerifier({ secrets: [newSecret, oldSecret] });
const schema = { type: "object", properties: { value: { type: "string" }, delivery: { type: "string" } },
  required: ["value", "delivery"], additionalProperties: false };
const verbs = [{ id: "record.append", version: "0.1.0", summary: "Append a test record.", inputSchema: schema,
  outputSchema: schema, effects: ["record.write"], visibility: "public", handler: "append" }];
const writes = [];
let release;
let entered;
const enteredPromise = new Promise((resolve) => { entered = resolve; });
const policy = async (_verb, actor) => actor.id === "webhook-service"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", reasons: [], code: "DENIED", message: "Service required." };
const runtime = createWorkflowRuntime({ verbs, policy, handlers: {
  append: async (_context, args) => {
    if (args.value === "fail") throw new Error("PRIVATE_FAILURE");
    if (args.value === "slow") {
      entered();
      await new Promise((resolve) => { release = resolve; });
    }
    writes.push({ ...args });
    return args;
  },
} });
const document = [
  'version: "1.0"',
  'permissions: [record.write]',
  'actions:',
  '  - verb: record.append',
  '    params: {value: "${inputs.event.value}", delivery: "${inputs.webhook.id}"}',
  '    returns: record',
].join("\n");
const deliveries = [];
const route = (id, verify = verifier, actor = { id: "webhook-service", type: "service" }) => ({
  id, verify, runtime, document, actor, context: { tenantId: "host-tenant" },
  onDelivery: (result) => deliveries.push(result),
});
const router = createWebhookRouter({ routes: [route("records"), route("denied",
  createStandardWebhookVerifier({ secrets: [deniedSecret] }), { id: "viewer", type: "user" })], maxBodyBytes: 1024 });
const signed = (id, payload, selectedSigner = signer, timestamp = new Date()) => {
  const body = Buffer.from(JSON.stringify(payload, null, 2));
  return { body, headers: {
    "webhook-id": id, "webhook-timestamp": String(Math.floor(timestamp.getTime() / 1000)),
    "webhook-signature": selectedSigner.sign(id, timestamp, body),
  } };
};
const dispatch = (id, payload) => router.dispatch({ routeId: "records", ...signed(id, payload) });

const initial = signed("first", { value: "hello", actor: { id: "attacker" }, context: { tenantId: "attacker" },
  workflowId: "untrusted-choice" });
const result = await router.dispatch({ routeId: "records", ...initial });
assert.equal(result.status, "processed");
assert.equal(result.workflowStatus, "ok", JSON.stringify(result));
assert.deepEqual(result.report.outputs.record, { value: "hello", delivery: "first" });
assert.equal(result.report.steps[0].receipt.actorId, "webhook-service");
assert.equal(result.report.steps[0].receipt.tenantId, "host-tenant");
assert.equal(deliveries.length, 1);
assert.deepEqual(await router.dispatch({ routeId: "records", ...initial }),
  { status: "duplicate", deliveryId: "first", previousStatus: "ok", inProgress: false });
assert.equal((await dispatch("first", { value: "changed" })).code, "DELIVERY_CONFLICT");
assert.equal(writes.length, 1);

const altered = { ...initial, body: Buffer.concat([initial.body, Buffer.from(" ")]) };
assert.equal((await router.dispatch({ routeId: "records", ...altered })).code, "AUTHENTICATION_FAILED");
assert.equal((await router.dispatch({ routeId: "records", ...signed("expired", { value: "old" }, signer,
  new Date(Date.now() - 600_000)) })).code, "AUTHENTICATION_FAILED");
assert.equal((await router.dispatch({ routeId: "records", ...signed("future", { value: "future" }, signer,
  new Date(Date.now() + 600_000)) })).code, "AUTHENTICATION_FAILED");
const malformedTime = signed("bad-time", { value: "bad" });
malformedTime.headers["webhook-timestamp"] += "junk";
assert.equal((await router.dispatch({ routeId: "records", ...malformedTime })).code, "AUTHENTICATION_FAILED");
const badBody = Buffer.from("not JSON");
const date = new Date();
assert.equal((await router.dispatch({ routeId: "records", body: badBody, headers: {
  "webhook-id": "bad-json", "webhook-timestamp": String(Math.floor(date.getTime() / 1000)),
  "webhook-signature": signer.sign("bad-json", date, badBody),
} })).code, "INVALID_PAYLOAD");
assert.equal((await router.dispatch({ routeId: "records", ...signed("wrong-key", { value: "bad" }, new Webhook(deniedSecret)) })).code,
  "AUTHENTICATION_FAILED");
assert.equal((await router.dispatch({ routeId: "missing", ...initial })).code, "UNKNOWN_ROUTE");
assert.equal(writes.length, 1);

const rotated = signed("rotated", { value: "rotation" }, new Webhook(newSecret));
rotated.headers["webhook-signature"] = "v1,bad " + rotated.headers["webhook-signature"];
assert.equal((await router.dispatch({ routeId: "records", ...rotated })).workflowStatus, "ok");
const denied = await router.dispatch({ routeId: "denied", ...signed("denied", { value: "denied" }, new Webhook(deniedSecret)) });
assert.equal(denied.workflowStatus, "denied");
assert.equal(denied.report.steps[0].receipt.status, "denied");
assert.equal(writes.some((write) => write.value === "denied"), false);

const slow = signed("slow", { value: "slow" });
const pending = router.dispatch({ routeId: "records", ...slow });
await enteredPromise;
assert.deepEqual(await router.dispatch({ routeId: "records", ...slow }),
  { status: "duplicate", deliveryId: "slow", previousStatus: null, inProgress: true });
release();
assert.equal((await pending).workflowStatus, "ok");
assert.equal((await router.dispatch({ routeId: "records", ...slow })).previousStatus, "ok");
assert.equal(writes.filter((write) => write.value === "slow").length, 1);

const failed = await dispatch("failed", { value: "fail" });
assert.equal(failed.workflowStatus, "error");
assert.equal(failed.report.steps[0].receipt.status, "error");
assert.equal((await dispatch("failed", { value: "fail" })).previousStatus, "error");

const handler = createWebhookHandler({ router, routeId: "records" });
assert.equal((await handler(new Request("https://example.test/webhook"))).status, 405);
assert.equal((await handler(new Request("https://example.test/webhook", { method: "POST", body: "x".repeat(1025) }))).status, 413);
const http = signed("http", { value: "http" });
const response = await handler(new Request("https://example.test/webhook", { method: "POST", headers: http.headers, body: http.body }));
assert.equal(response.status, 200);
assert.deepEqual(await response.json(), { status: "processed", deliveryId: "http", workflowStatus: "ok" });
const httpFailure = signed("http-failure", { value: "fail" });
const acknowledged = await handler(new Request("https://example.test/webhook", { method: "POST", headers: httpFailure.headers, body: httpFailure.body }));
assert.equal(acknowledged.status, 200);
assert.deepEqual(await acknowledged.json(), { status: "processed", deliveryId: "http-failure", workflowStatus: "error" });

let time = 1000;
const smallStore = new MemoryWebhookStore({ clock: () => time, retentionMs: 10, maxEntries: 1 });
const key = { routeId: "route", deliveryId: "one", digest: "a".repeat(64) };
assert.equal(smallStore.claim(key).status, "claimed");
time += 100;
assert.equal(smallStore.claim({ ...key, deliveryId: "two" }).status, "capacity");
smallStore.complete({ ...key, outcome: "ok" });
assert.equal(smallStore.claim(key).status, "duplicate");
time += 10;
assert.equal(smallStore.claim({ ...key, deliveryId: "two" }).status, "claimed");

const storage = new MemoryWebhookStore();
const storageFailure = createWebhookRouter({ routes: [route("storage")], deliveryStore: {
  claim: (identity) => storage.claim(identity), complete: () => { throw new Error("write failed"); },
} });
const storageEvent = signed("store-fail", { value: "stored" });
assert.equal((await storageFailure.dispatch({ routeId: "storage", ...storageEvent })).storageError, true);
assert.equal((await storageFailure.dispatch({ routeId: "storage", ...storageEvent })).inProgress, true);
assert.equal(writes.filter((write) => write.value === "stored").length, 1);

const unavailableStore = createWebhookRouter({ routes: [route("unavailable")], deliveryStore: {
  claim() { throw new Error("store unavailable"); }, complete() { throw new Error("unused"); },
} });
assert.equal((await unavailableStore.dispatch({ routeId: "unavailable", ...signed("unavailable", { value: "must not write" }) })).code, "STORE_UNAVAILABLE");
assert.ok(!writes.some((write) => write.value === "must not write"));

const mappedRouter = createWebhookRouter({ routes: [{ ...route("mapped"),
  mapInputs: ({ payload, deliveryId }) => ({ event: { value: payload.message }, webhook: { id: deliveryId } }) }] });
assert.equal((await mappedRouter.dispatch({ routeId: "mapped", ...signed("mapped-id", { message: "mapped" }) })).workflowStatus, "ok");
console.log("Verified Standard Webhooks authentication, key rotation, timestamps, raw-body integrity, idempotency, HTTP dispatch, workflow policies, and receipts.");
