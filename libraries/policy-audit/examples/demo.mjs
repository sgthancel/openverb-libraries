import assert from "node:assert/strict";
import { createPolicyEngine } from "@openverb/policy";
import { createRuntime } from "@openverb/runtime";
import { ReceiptStore } from "@openverb/receipt-store";
import { auditPolicyEvidence, auditPolicyCases } from "@openverb/policy-audit";

const idSchema = {
  type: "object", properties: { id: { type: "string", minLength: 1 } },
  required: ["id"], additionalProperties: false,
};
const verbs = [
  { id: "record.read", version: "0.1.0", summary: "Read a record.", inputSchema: idSchema, outputSchema: idSchema,
    effects: ["record.read"], visibility: "public", handler: "records/read" },
  { id: "record.write", version: "0.1.0", summary: "Write a record.", inputSchema: idSchema, outputSchema: idSchema,
    effects: ["record.write"], visibility: "public", handler: "records/write", policy: { rolesAllowed: ["editor"] },
    billing: { meterKey: "writes", defaultDelta: 1 } },
];
const policy = createPolicyEngine({
  tiers: [
    { id: "reader", allow: { verbs: ["record.read"] }, deny: { effects: ["record.write"] } },
    { id: "writer", allow: { verbs: ["record.read", "record.write"] }, quotas: { writes: 2 } },
  ],
  quotaTracker: { getUsage: async (tenant) => tenant === "quota-full" ? 2 : 0,
    incrementUsage: async () => { throw new Error("Audit must not increment usage."); } },
});
const editor = { id: "editor", type: "user", roles: ["editor"] };
const viewer = { id: "viewer", type: "user", roles: ["viewer"] };
const test = (name, verbId, actor, planId, expect, tenantId = "demo") => ({
  name, verbId, verbVersion: "0.1.0", actor, context: { tenantId, planId }, expect,
});
const cases = [
  test("reader read", "record.read", viewer, "reader", { decision: "allow" }),
  test("reader write", "record.write", editor, "reader", { decision: "deny", code: "tier_denied" }),
  test("viewer write", "record.write", viewer, "writer", { decision: "deny", code: "role_denied" }),
  test("editor write", "record.write", editor, "writer", { decision: "allow" }),
  test("quota exceeded", "record.write", editor, "writer", { decision: "deny", code: "quota_exceeded" }, "quota-full"),
  test("unknown plan", "record.read", viewer, "missing", { decision: "deny", code: "unknown_tier" }),
];
const matrix = await auditPolicyCases({ verbs, policy, cases });
assert.equal(matrix.ok, true, JSON.stringify(matrix));
assert.deepEqual(matrix.coverage.map(({ allowed, denied }) => [allowed, denied]), [[1, 1], [1, 3]]);
const unexpected = await auditPolicyCases({ verbs, policy, cases: [{ ...cases[1], expect: { decision: "allow" } }] });
assert.equal(unexpected.ok, false);
assert.equal(unexpected.cases[0].issue, "unexpected_decision");
await assert.rejects(auditPolicyCases({ verbs, policy, cases: [cases[0], cases[0]] }), /unique/);
const malformed = await auditPolicyCases({ verbs, policy: async () => ({ decision: "allow" }), cases: [cases[0]] });
assert.equal(malformed.cases[0].issue, "invalid_decision");
const broken = await auditPolicyCases({ verbs, policy: async () => { throw new Error("failure"); }, cases: [cases[0]] });
assert.equal(broken.cases[0].issue, "policy_threw");

const writes = [];
const config = { verbs, policy, handlers: {
  "records/read": async (_context, args) => args,
  "records/write": async (_context, args) => { writes.push(args.id); return args; },
} };
const events = [];
const receipts = [];
const expectations = [];
const store = new ReceiptStore(":memory:");
try {
  for (const item of cases) {
    const response = await createRuntime(config).execute({
      verbId: item.verbId, args: { id: "001" }, actor: item.actor, context: item.context,
    });
    receipts.push(response.receipt);
    store.record(response.receipt);
    events.push(...response.events);
    expectations.push({ executionId: response.receipt.executionId, ...item.expect });
  }
  const failed = await createRuntime(config).execute({
    verbId: "record.read", args: {}, actor: viewer, context: { tenantId: "demo", planId: "reader" },
  });
  assert.equal(failed.ok, false);
  receipts.push(failed.receipt);
  store.record(failed.receipt);
  events.push(...failed.events);
  expectations.push({ executionId: failed.receipt.executionId, decision: "none" });
  assert.deepEqual(writes, ["001"]);
  const history = [...verbs, { ...verbs[0], version: "0.2.0", effects: ["record.inspect"] }];
  const report = auditPolicyEvidence({ verbs: history, receipts: store.list({ limit: 1000 }), events, expectations });
  assert.equal(report.ok, true, JSON.stringify(report));
  assert.equal(report.executions.length, 7);
  assert.deepEqual(report.effects.find((entry) => entry.effect === "record.read"),
    { effect: "record.read", executions: 3, allowed: 1, denied: 1, unresolved: 1 });
  assert.deepEqual(report.effects.find((entry) => entry.effect === "record.write"),
    { effect: "record.write", executions: 4, allowed: 1, denied: 3, unresolved: 0 });
  assert.equal(report.effects.some((entry) => entry.effect === "record.inspect"), false);

  const altered = structuredClone(events);
  const allowed = altered.find((event) => event.type === "policy.allowed");
  allowed.data.decision.decision = "deny";
  altered.push({ ...events[0], executionId: "orphan" });
  const bad = auditPolicyEvidence({ verbs, receipts: [...receipts, receipts[0]], events: altered, expectations });
  for (const code of ["duplicate_receipt", "invalid_policy_event", "receipt_policy_mismatch", "orphan_event", "unexpected_decision"]) {
    assert.ok(bad.findings.some((finding) => finding.code === code), code);
  }
  const missing = auditPolicyEvidence({ verbs, receipts, events: [], expectations });
  assert.ok(missing.findings.some((finding) => finding.code === "receipt_policy_mismatch"));
  assert.ok(missing.findings.some((finding) => finding.code === "missing_error_event"));
  const unknown = auditPolicyEvidence({ verbs: verbs.slice(1), receipts, events });
  assert.ok(unknown.findings.some((finding) => finding.code === "unknown_verb_version"));
  assert.equal(auditPolicyEvidence({ verbs, receipts: [], events: [] }).ok, false);
  const duplicateEvents = auditPolicyEvidence({ verbs, receipts, events: [...events, events[0]] });
  assert.ok(duplicateEvents.findings.some((finding) => finding.code === "multiple_policy_events"));
  const raw = createRuntime(config);
  const first = await raw.execute({ verbId: "record.read", args: { id: "1" }, actor: viewer, context: { planId: "reader" } });
  const second = await raw.execute({ verbId: "record.read", args: { id: "2" }, actor: viewer, context: { planId: "reader" } });
  const repeated = auditPolicyEvidence({ verbs, receipts: [first.receipt, second.receipt], events: second.events });
  assert.ok(repeated.findings.some((finding) => finding.code === "duplicate_receipt"));
} finally {
  store.close();
}
console.log("Verified real role, tier and quota policy decisions, receipt-store evidence, declared effects, historical versions, and inconsistent authorization detection.");
