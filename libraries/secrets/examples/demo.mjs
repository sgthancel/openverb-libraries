import assert from "node:assert/strict";
import { SecretResolver, createEnvironmentSecretProvider, createSecretRuntime } from "@openverb/secrets";

const first = "fixture-token-first-1234";
const rotated = "fixture-token-rotated-5678";
const environment = { SERVICE_TOKEN: first, UNRELATED_TOKEN: "unrelated-fixture-value" };
const envProvider = createEnvironmentSecretProvider({ variables: { token: "SERVICE_TOKEN" }, environment });
assert.equal(envProvider({ key: "unrelated" }), undefined);
const accesses = [];
let reads = 0;
const resolver = new SecretResolver({
  providers: [
    { id: "environment", resolve: (input) => { reads++; return envProvider(input); } },
    { id: "remote", resolve: async ({ key }) => {
      if (key === "broken") throw new Error("private-provider-error");
      return null;
    } },
  ],
  bindings: [
    { verbId: "service.call", verbVersion: "0.1.0", alias: "credential", providerId: "environment", key: "token" },
    { verbId: "service.call", verbVersion: "0.1.0", alias: "broken", providerId: "remote", key: "broken" },
    { verbId: "service.call", verbVersion: "0.1.0", alias: "absent", providerId: "remote", key: "absent" },
  ],
  authorize: async ({ actor, context }) => actor.id === "service" && context.tenantId === "allowed",
  onAccess: (entry) => accesses.push(entry),
});
const input = { type: "object", properties: { action: { type: "string" } }, required: ["action"], additionalProperties: false };
const output = { type: "object", properties: { ok: { type: "boolean" } }, required: ["ok"], additionalProperties: false };
const verb = { id: "service.call", version: "0.1.0", summary: "Call a test service.", inputSchema: input, outputSchema: output,
  effects: ["service.read"], visibility: "public", handler: "call" };
const other = { ...verb, id: "service.other" };
const tokens = [];
let retainedScope;
let retainedEvent;
const config = {
  verbs: [verb, other],
  policy: async (_verb, actor) => actor.id === "blocked"
    ? { decision: "deny", reasons: [], code: "DENIED", message: "Denied by policy." }
    : { decision: "allow", reasons: [] },
  handlers: { call: async (context, { action }) => {
    const { secrets } = context.adapters;
    retainedScope = secrets;
    retainedEvent = context.emitEvent;
    const alias = action === "unknown" ? "UNRELATED_TOKEN" : action === "broken" ? "broken" : action === "absent" ? "absent" : "credential";
    return secrets.use(alias, async (value) => {
      if (action === "leak-result") return { ok: true, token: value };
      if (action === "leak-event") context.emitEvent({ type: "test.event", data: { token: value } });
      if (action === "leak-error") throw new Error("Service error: " + value);
      if (action === "leak-log") context.logger.info("Service token", new Map([["token", value]]));
      tokens.push(value);
      context.emitEvent({ type: "service.called", data: { ok: true } });
      return { ok: true };
    });
  } },
};
const runtime = createSecretRuntime({ ...config, resolver });
const request = (action = "call", id = "service", tenantId = "allowed", verbId = "service.call") => ({
  verbId, args: { action }, actor: { id, type: "service" }, context: { tenantId },
});
const responses = [];
async function execute(...args) {
  const response = await runtime.execute(request(...args));
  responses.push(response);
  return response;
}
assert.equal((await execute()).ok, true);
assert.deepEqual(tokens, [first]);
assert.equal(reads, 1);
await assert.rejects(retainedScope.use("credential", (value) => value), /closed/);
assert.throws(() => retainedEvent({ type: "late", data: { value: first } }), /blocked/);
assert.equal((await execute("call", "blocked")).denied, true);
assert.equal(reads, 1);
assert.equal((await execute("call", "service", "unauthorized")).ok, false);
assert.equal(reads, 1);
assert.equal((await execute("call", "other")).ok, false);
assert.equal((await execute("unknown")).ok, false);
assert.equal((await execute("call", "service", "allowed", "service.other")).ok, false);
assert.equal(reads, 1);

environment.SERVICE_TOKEN = rotated;
assert.equal((await execute()).ok, true);
assert.deepEqual(tokens, [first, rotated]);
assert.match((await execute("broken")).error, /Secret resolution failed/);
assert.match((await execute("absent")).error, /Secret unavailable/);
assert.match((await execute("leak-result")).error, /Secret-bearing result blocked/);
assert.match((await execute("leak-event")).error, /Secret-bearing event blocked/);
assert.match((await execute("leak-error")).error, /Secret-bearing handler error blocked/);
const original = console.log;
const logs = [];
try {
  console.log = (...args) => logs.push(args);
  assert.equal((await execute("leak-log")).ok, true);
} finally {
  console.log = original;
}
assert.equal(logs.length, 0);
assert.ok(accesses.some((entry) => entry.status === "granted"));
assert.ok(accesses.some((entry) => entry.status === "denied"));
assert.ok(accesses.some((entry) => entry.status === "unavailable"));
const serialized = JSON.stringify({ responses, accesses });
for (const secret of [first, rotated, environment.UNRELATED_TOKEN, "private-provider-error"]) {
  assert.equal(serialized.includes(secret), false);
}
assert.equal(new Set(responses.map((response) => response.receipt.executionId)).size, responses.length);
assert.equal(accesses.some((entry) => Object.hasOwn(entry, "key")), false);
const updated = createSecretRuntime({ ...config, verbs: [{ ...verb, version: "0.2.0" }, other], resolver });
assert.equal((await updated.execute(request())).ok, false);
console.log("Verified scoped credential resolution, runtime policy and tenant restrictions, rotation, closed scopes, redacted failures, and secret-free results and events.");
