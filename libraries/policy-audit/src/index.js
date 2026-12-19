import { validateManifest } from "@openverb/manifest-validator";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";
const statuses = ["ok", "denied", "error"];
const decisions = ["allow", "deny", "none"];
const key = (id, version) => JSON.stringify([id, version]);

function definitions(verbs) {
  if (!Array.isArray(verbs)) throw new TypeError("Provide runtime verb definitions.");
  const index = new Map();
  for (const verb of structuredClone(verbs)) {
    const report = validateManifest(verb);
    if (!report.valid || report.format !== "runtime" || !object(verb) || !text(verb.id) || !text(verb.version)) {
      const error = new TypeError("Invalid OpenVerb runtime definition.");
      error.issues = report.issues;
      throw error;
    }
    const identity = key(verb.id, verb.version);
    if (index.has(identity)) throw new TypeError("Duplicate verb and version: " + verb.id);
    index.set(identity, verb);
  }
  return index;
}

function timestamp(value) {
  return typeof value === "string" && Number.isFinite(Date.parse(value)) && new Date(value).toISOString() === value;
}

function validDecision(decision) {
  return object(decision) && ["allow", "deny"].includes(decision.decision) &&
    Array.isArray(decision.reasons) && decision.reasons.every((reason) => typeof reason === "string") &&
    (decision.decision !== "deny" || (text(decision.code) && text(decision.message)));
}

function validReceipt(receipt) {
  return object(receipt) &&
    ["executionId", "verbId", "verbVersion", "actorId", "tenantId"].every((field) => text(receipt[field])) &&
    timestamp(receipt.timestamp) && statuses.includes(receipt.status) &&
    Number.isSafeInteger(receipt.durationMs) && receipt.durationMs >= 0;
}

function validEvent(event) {
  return object(event) && text(event.executionId) && text(event.type) && timestamp(event.timestamp) && object(event.data);
}

/** Audit a complete batch of runtime receipts and events without calling a policy or handler. */
export function auditPolicyEvidence({ verbs, receipts, events, expectations = [] }) {
  const catalog = definitions(verbs);
  if (!Array.isArray(receipts) || !Array.isArray(events) || !Array.isArray(expectations)) {
    throw new TypeError("Supply receipt, event, and expectation arrays.");
  }
  const expected = new Map();
  for (const expectation of expectations) {
    if (!object(expectation) || !text(expectation.executionId) || !decisions.includes(expectation.decision) ||
        (expectation.code !== undefined && (expectation.decision !== "deny" || !text(expectation.code))) ||
        expected.has(expectation.executionId)) {
      throw new TypeError("Expectations require a unique execution ID and expected policy decision.");
    }
    expected.set(expectation.executionId, expectation);
  }

  const findings = [];
  const finding = (code, executionId, message) => findings.push({ code, executionId, message });
  const receiptIndex = new Map();
  const eventIndex = new Map();
  for (const receipt of receipts) {
    const id = receipt?.executionId;
    if (!validReceipt(receipt)) {
      finding("invalid_receipt", text(id) ? id : null, "Receipt fields are incomplete or invalid.");
      continue;
    }
    if (receiptIndex.has(id)) {
      finding("duplicate_receipt", id, "Execution ID occurs in more than one receipt.");
      continue;
    }
    receiptIndex.set(id, receipt);
  }
  for (const event of events) {
    const id = event?.executionId;
    if (!validEvent(event)) {
      finding("invalid_event", text(id) ? id : null, "Event fields are incomplete or invalid.");
      continue;
    }
    if (!eventIndex.has(id)) eventIndex.set(id, []);
    eventIndex.get(id).push(event);
  }
  if (receiptIndex.size === 0) finding("no_receipts", null, "No valid execution receipts were supplied.");
  for (const id of eventIndex.keys()) {
    if (!receiptIndex.has(id)) finding("orphan_event", id, "Events have no matching valid receipt.");
  }
  for (const id of expected.keys()) {
    if (!receiptIndex.has(id)) finding("missing_expected_receipt", id, "Expected execution has no matching receipt.");
  }

  const executions = [];
  const effects = new Map();
  for (const [id, receipt] of receiptIndex) {
    const verb = catalog.get(key(receipt.verbId, receipt.verbVersion));
    if (!verb) finding("unknown_verb_version", id, "Receipt references a verb version absent from the supplied definitions.");
    const records = eventIndex.get(id) ?? [];
    const policyEvents = records.filter((event) => event.type === "policy.allowed" || event.type === "policy.denied");
    let decision = "none";
    let denialCode = null;
    if (policyEvents.length > 1) {
      decision = "ambiguous";
      finding("multiple_policy_events", id, "More than one policy decision event was recorded.");
    } else if (policyEvents.length === 1) {
      const event = policyEvents[0];
      const payload = event.data.decision;
      const eventDecision = event.type === "policy.allowed" ? "allow" : "deny";
      if (!validDecision(payload) || payload.decision !== eventDecision || event.data.verbId !== receipt.verbId) {
        decision = "invalid";
        finding("invalid_policy_event", id, "Policy event type, decision payload, or verb ID disagrees.");
      } else {
        decision = payload.decision;
        if (decision === "deny") denialCode = payload.code;
      }
    }
    if ((receipt.status === "ok" && decision !== "allow") ||
        (receipt.status === "denied" && decision !== "deny") ||
        (receipt.status === "error" && !["allow", "none"].includes(decision))) {
      finding("receipt_policy_mismatch", id, "Receipt status is inconsistent with the recorded policy decision.");
    }
    const hasErrorEvent = records.some((event) => event.type === "handler.error");
    if (receipt.status !== "error" && hasErrorEvent) {
      finding("unexpected_handler_error", id, "Handler error event accompanies a non-error receipt.");
    } else if (receipt.status === "error" && verb && !hasErrorEvent) {
      finding("missing_error_event", id, "Known-verb error receipt lacks the runtime error event.");
    }
    const expectation = expected.get(id);
    if (expectation && (expectation.decision !== decision ||
        (expectation.code !== undefined && expectation.code !== denialCode))) {
      finding("unexpected_decision", id, "Recorded decision or denial code differs from the supplied expectation.");
    }
    const declaredEffects = verb ? [...new Set(verb.effects)] : null;
    for (const effect of declaredEffects ?? []) {
      if (!effects.has(effect)) effects.set(effect, { effect, executions: 0, allowed: 0, denied: 0, unresolved: 0 });
      const totals = effects.get(effect);
      totals.executions++;
      if (decision === "allow") totals.allowed++;
      else if (decision === "deny") totals.denied++;
      else totals.unresolved++;
    }
    executions.push({ executionId: id, verbId: receipt.verbId, verbVersion: receipt.verbVersion,
      actorId: receipt.actorId, tenantId: receipt.tenantId, status: receipt.status,
      decision, denialCode, effects: declaredEffects });
  }
  return { ok: findings.length === 0, findings, executions, effects: [...effects.values()] };
}

/** Probe a host-provided policy using explicit authorization expectations, without executing verbs. */
export async function auditPolicyCases({ verbs, policy, cases }) {
  const catalog = definitions(verbs);
  if (typeof policy !== "function" || !Array.isArray(cases) || cases.length === 0) {
    throw new TypeError("Provide a policy and at least one authorization case.");
  }
  const fixtures = structuredClone(cases);
  const names = new Set();
  const coverage = new Map([...catalog.values()].map((verb) => [key(verb.id, verb.version),
    { verbId: verb.id, verbVersion: verb.version, allowed: 0, denied: 0 }]));
  for (const item of fixtures) {
    if (!object(item) || !text(item.name) || names.has(item.name) || !text(item.verbId) || !text(item.verbVersion) ||
        !catalog.has(key(item.verbId, item.verbVersion)) || !object(item.actor) || !text(item.actor.id) ||
        !["user", "ai", "service", "system"].includes(item.actor.type) || !object(item.context) ||
        !object(item.expect) || !["allow", "deny"].includes(item.expect.decision) ||
        (item.expect.decision === "deny" && !text(item.expect.code)) ||
        (item.expect.decision === "allow" && item.expect.code !== undefined)) {
      throw new TypeError("Each case needs a unique name, declared verb version, actor, context and explicit decision expectation.");
    }
    names.add(item.name);
  }
  const results = [];
  for (const item of fixtures) {
    const identity = key(item.verbId, item.verbVersion);
    const verb = catalog.get(identity);
    const result = { name: item.name, verbId: verb.id, verbVersion: verb.version,
      expected: item.expect.decision, decision: null, denialCode: null, passed: false, issue: null };
    try {
      const decision = await policy(structuredClone(verb), structuredClone(item.actor), structuredClone(item.context));
      if (!validDecision(decision)) result.issue = "invalid_decision";
      else {
        result.decision = decision.decision;
        result.denialCode = decision.decision === "deny" ? decision.code : null;
        result.passed = result.decision === item.expect.decision &&
          (result.decision === "allow" || result.denialCode === item.expect.code);
        if (!result.passed) result.issue = "unexpected_decision";
        else coverage.get(identity)[result.decision === "allow" ? "allowed" : "denied"]++;
      }
    } catch {
      result.issue = "policy_threw";
    }
    results.push(result);
  }
  return { ok: results.every((result) => result.passed), cases: results, coverage: [...coverage.values()] };
}
