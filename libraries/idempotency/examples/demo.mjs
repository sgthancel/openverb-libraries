import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createRuntime } from "@openverb/runtime";
import { createPolicyEngine } from "@openverb/policy";
import { IdempotencyStore, createIdempotentRuntime } from "@openverb/idempotency";

const definition = {
  id: "record.write", version: "0.1.0", summary: "Write a record.",
  inputSchema: { type: "object", properties: { id: { type: "string" }, value: { type: "string" } },
    required: ["id", "value"], additionalProperties: false },
  outputSchema: { type: "object", properties: { id: { type: "string" }, value: { type: "string" } },
    required: ["id", "value"], additionalProperties: false },
  visibility: "public", effects: ["record.write"], handler: "records/write",
  policy: { rolesAllowed: ["editor"] },
};
const policy = createPolicyEngine({ tiers: [{ id: "editor", allow: { verbs: [definition.id] } }] });
const actor = { id: "alice", type: "user", roles: ["editor"] };
const request = (value = "original", identity = actor, tenantId = "demo") => ({
  verbId: definition.id, args: { id: "001", value }, actor: identity, context: { tenantId, planId: "editor" },
});
const receipts = [];
let writes = 0;
let permitted = true;
let release;
let entered;
const gate = new Promise((resolve) => { release = resolve; });
const started = new Promise((resolve) => { entered = resolve; });
const runtime = createRuntime({ verbs: [definition], policy, onReceipt: (receipt) => receipts.push(receipt),
  handlers: { "records/write": async (_context, args) => {
    writes++;
    if (args.value === "original") { entered(); await gate; }
    if (args.value === "fail") throw new Error("Storage unavailable.");
    return args;
  } },
});
const authorize = async ({ verb, request }) =>
  permitted && (await policy(verb, request.actor, request.context)).decision === "allow";
const root = mkdtempSync(join(tmpdir(), "openverb-idempotency-"));
const path = join(root, "claims.sqlite");
let first = new IdempotencyStore(path);
let second = new IdempotencyStore(path);
try {
  const wrap = (store) => createIdempotentRuntime({ runtime, store, authorize });
  const one = wrap(first);
  const two = wrap(second);
  const pending = one.execute(request(), { key: "order-1" });
  await started;
  assert.equal((await two.execute(request(), { key: "order-1" })).status, "in_progress");
  assert.equal((await two.execute(request("changed"), { key: "order-1" })).status, "conflict");
  assert.throws(() => first.close(), /active/);
  release();
  const completed = await pending;
  assert.equal(completed.status, "completed");
  assert.equal(completed.replayed, false);
  assert.equal(completed.response.ok, true);
  const equivalent = request();
  equivalent.args = { value: "original", id: "001" };
  const replay = await two.execute(equivalent, { key: "order-1" });
  assert.equal(replay.replayed, true);
  assert.deepEqual(replay.response, completed.response);
  replay.response.receipt.executionId = "tampered";
  assert.equal(writes, 1);
  assert.equal(receipts.length, 1);

  permitted = false;
  assert.equal((await two.execute(request(), { key: "order-1" })).status, "unauthorized");
  permitted = true;
  assert.equal((await two.execute(request("new", { ...actor, id: "bob" }), { key: "order-1" })).response.ok, true);
  assert.equal((await two.execute(request("new", actor, "other"), { key: "order-1" })).response.ok, true);
  const failed = await two.execute(request("fail"), { key: "failed" });
  assert.equal(failed.response.ok, false);
  assert.equal((await one.execute(request("fail"), { key: "failed" })).replayed, true);
  assert.equal(writes, 4);
  assert.equal(receipts.length, 4);

  let uncertainCalls = 0;
  const uncertain = { key: "uncertain", verb: definition, request: request("uncertain"), authorize,
    run: async () => { uncertainCalls++; throw new Error("Connection lost."); } };
  assert.equal((await first.execute(uncertain)).status, "uncertain");
  assert.equal((await second.execute(uncertain)).status, "uncertain");
  assert.equal(uncertainCalls, 1);
  await assert.rejects(one.execute(request(), { key: "" }), /scoped key/);
  first.close(); first = null;
  second.close(); second = null;
  first = new IdempotencyStore(path);
  const reopened = wrap(first);
  assert.deepEqual((await reopened.execute(request(), { key: "order-1" })).response, completed.response);
  assert.equal((await first.execute(uncertain)).status, "uncertain");
  const changed = { ...definition, version: "0.2.0" };
  assert.equal((await first.execute({ ...uncertain, key: "order-1", verb: changed, request: request() })).status, "conflict");
  assert.equal(writes, 4);
} finally {
  release();
  if (first) first.close();
  if (second) second.close();
  rmSync(root, { recursive: true, force: true });
}
console.log("Idempotency installed-package demo passed.");
