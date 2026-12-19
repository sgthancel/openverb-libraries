import assert from "node:assert/strict";
import { createPolicyEngine } from "@openverb/policy";
import { runConformance } from "@openverb/conformance";
import { ApprovalStore, createApprovalRuntime } from "@openverb/approvals";

const schema = {
  $id: "urn:openverb:approval-demo-input",
  type: "object", properties: { id: { type: "string", minLength: 1 }, value: { type: "string" } },
  required: ["id", "value"], additionalProperties: false,
};
const output = { type: "object", properties: { id: { type: "string" }, value: { type: "string" } },
  required: ["id", "value"], additionalProperties: false };
const verbs = [
  { id: "record.read", version: "0.1.0", summary: "Read a record.", inputSchema: { type: "object", properties: {},
    additionalProperties: false }, outputSchema: { type: "array", items: output }, effects: [], visibility: "public", handler: "records/read" },
  { id: "record.write", version: "0.1.0", summary: "Write a record.", inputSchema: schema, outputSchema: output,
    effects: ["record.write"], visibility: "public", handler: "records/write", policy: { rolesAllowed: ["editor"] } },
];
const policy = createPolicyEngine({ tiers: [{ id: "editor", allow: { verbs: ["record.read", "record.write"] } }] });
const actor = { id: "editor", type: "user", roles: ["editor"] };
const reviewer = { id: "reviewer", type: "user", roles: ["reviewer"] };
let time = 1_000;
const approvals = new ApprovalStore({
  clock: () => time, defaultTtlMs: 100,
  authorizeReviewer: async ({ reviewer, approval }) =>
    reviewer.roles?.includes("reviewer") && approval.request.context.tenantId === "demo",
});
const writes = [];
const receipts = [];
const config = { verbs, policy, onReceipt: (receipt) => receipts.push(receipt), handlers: {
  "records/read": async () => structuredClone(writes),
  "records/write": async (_context, args) => {
    if (args.id === "fail") throw new Error("Storage failed.");
    writes.push(structuredClone(args));
    return args;
  },
} };
const runtime = createApprovalRuntime({ ...config, approvals, requiresApproval: ({ verb }) => verb.effects.length > 0 });
const request = (id = "001", value = "Reviewed", identity = actor, tenantId = "demo") => ({
  verbId: "record.write", args: { id, value }, actor: identity, context: { tenantId, planId: "editor" },
});
const approve = async (pending) => approvals.decide(pending.id, { reviewer, decision: "approve", reason: "Reviewed exact change." });
const pending = runtime.requestApproval(request());
assert.equal(pending.status, "pending");
assert.equal((await runtime.execute(request())).reason.code, "APPROVAL_REQUIRED");
assert.equal((await runtime.execute(request(), { approvalId: pending.id })).reason.code, "APPROVAL_PENDING");
await assert.rejects(approvals.decide(pending.id, { reviewer: { ...reviewer, type: "ai" }, decision: "approve" }), /human/);
await assert.rejects(approvals.decide(pending.id, { reviewer: actor, decision: "approve" }), /not authorized/);
assert.equal(approvals.get(pending.id).status, "pending");
const approved = await approve(pending);
assert.equal(approved.status, "approved");
approved.request.args.value = "tampered";
assert.equal(approvals.get(pending.id).request.args.value, "Reviewed");
assert.equal((await runtime.execute(request("001", "Different"), { approvalId: pending.id })).reason.code, "APPROVAL_MISMATCH");
assert.equal((await runtime.execute(request("001", "Reviewed", { ...actor, id: "other" }), { approvalId: pending.id })).reason.code, "APPROVAL_MISMATCH");
assert.equal((await runtime.execute(request("001", "Reviewed", actor, "other"), { approvalId: pending.id })).reason.code, "APPROVAL_MISMATCH");
const reshuffled = request();
reshuffled.args = { value: "Reviewed", id: "001" };
const concurrent = await Promise.all([
  runtime.execute(reshuffled, { approvalId: pending.id }),
  runtime.execute(request(), { approvalId: pending.id }),
]);
assert.equal(concurrent.filter((result) => result.ok).length, 1);
assert.equal(concurrent.find((result) => result.denied).reason.code, "APPROVAL_CONSUMED");
assert.equal(approvals.get(pending.id).status, "consumed");
assert.deepEqual(writes, [{ id: "001", value: "Reviewed" }]);

const rejected = runtime.requestApproval(request("002"));
await approvals.decide(rejected.id, { reviewer, decision: "deny" });
assert.equal((await runtime.execute(request("002"), { approvalId: rejected.id })).reason.code, "APPROVAL_DENIED");

const expired = runtime.requestApproval(request("003"), { ttlMs: 5 });
await approve(expired);
time += 5;
assert.equal((await runtime.execute(request("003"), { approvalId: expired.id })).reason.code, "APPROVAL_EXPIRED");
assert.equal(approvals.get(expired.id).status, "expired");
const delayed = runtime.requestApproval(request("004"), { ttlMs: 5 });
time += 5;
await assert.rejects(approve(delayed), /not pending/);

const unauthorizedRequest = request("005", "Reviewed", { ...actor, roles: ["viewer"] });
const unauthorized = runtime.requestApproval(unauthorizedRequest);
await approve(unauthorized);
assert.equal((await runtime.execute(unauthorizedRequest, { approvalId: unauthorized.id })).reason.code, "role_denied");
assert.equal(approvals.get(unauthorized.id).status, "approved");

const failed = runtime.requestApproval(request("fail"));
await approve(failed);
assert.equal((await runtime.execute(request("fail"), { approvalId: failed.id })).ok, false);
assert.equal(approvals.get(failed.id).status, "consumed");
assert.equal((await runtime.execute(request("fail"), { approvalId: failed.id })).reason.code, "APPROVAL_CONSUMED");

const changedDefinition = runtime.requestApproval(request("006"));
await approve(changedDefinition);
assert.equal(approvals.consume(changedDefinition.id, { verb: { ...verbs[1], version: "0.2.0" }, request: request("006") }).code, "APPROVAL_MISMATCH");
const newerDefinition = { ...verbs[1], version: "0.2.0", inputSchema: { ...schema, $id: "urn:openverb:approval-demo-input-v2" } };
const newer = createApprovalRuntime({ ...config, verbs: [verbs[0], newerDefinition],
  approvals, requiresApproval: ({ verb }) => verb.effects.length > 0 });
assert.equal((await newer.execute(request("006"), { approvalId: changedDefinition.id })).reason.code, "APPROVAL_MISMATCH");
assert.equal(approvals.get(changedDefinition.id).status, "approved");

assert.throws(() => runtime.requestApproval({ ...request(), args: {} }), /Invalid approval input/);
const forged = request("007");
forged.context.approvalId = pending.id;
assert.equal((await runtime.execute(forged)).reason.code, "APPROVAL_REQUIRED");

const racing = runtime.requestApproval(request("008"));
const decisions = await Promise.allSettled([approve(racing), approvals.decide(racing.id, { reviewer, decision: "deny" })]);
assert.equal(decisions.filter(({ status }) => status === "fulfilled").length, 1);
assert.equal(approvals.get(racing.id).status, "approved");

let finishAuthorization;
const slowStore = new ApprovalStore({ clock: () => time, defaultTtlMs: 5,
  authorizeReviewer: () => new Promise((resolve) => { finishAuthorization = resolve; }) });
const slowPending = slowStore.request({ verb: verbs[1], request: request("slow") });
const slowDecision = slowStore.decide(slowPending.id, { reviewer, decision: "approve" });
time += 5;
finishAuthorization(true);
await assert.rejects(slowDecision, /no longer pending/);
assert.equal(slowStore.get(slowPending.id).status, "expired");

const fixtureRequest = request("009", "Conformance");
const fixtureApproval = runtime.requestApproval(fixtureRequest);
await approve(fixtureApproval);
const readRequest = { verbId: "record.read", args: {}, actor, context: { tenantId: "demo", planId: "editor" } };
const report = await runConformance({ verbs, runtime: {
  introspect: runtime.introspect,
  execute: (req) => runtime.execute(req, req.verbId === "record.write" ? { approvalId: fixtureApproval.id } : {}),
}, fixtures: [
  { name: "approved write", request: fixtureRequest, expect: { status: "ok", result: fixtureRequest.args } },
  { name: "read without approval", request: readRequest, expect: { status: "ok", result: [
    { id: "001", value: "Reviewed" }, { id: "009", value: "Conformance" },
  ] } },
] });
assert.equal(report.ok, true, JSON.stringify(report));
assert.equal(new Set(receipts.map((receipt) => receipt.executionId)).size, receipts.length);
console.log("Verified human review, exact request binding, concurrent single-use approvals, expiration, policy rechecks, receipt isolation, and OpenVerb conformance.");
