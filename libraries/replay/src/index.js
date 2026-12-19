import { isDeepStrictEqual } from "node:util";
import Ajv from "ajv";
import { validateManifest } from "@openverb/manifest-validator";
import { auditPolicyEvidence } from "@openverb/policy-audit";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";

// Preserve JSON data and omit undefined optional object fields as JSON serialization does.
function jsonSnapshot(value, parents = new Set(), omitUndefined = true) {
  if (value === null || typeof value === "string" || typeof value === "boolean") return value;
  if (typeof value === "number" && Number.isFinite(value)) return Object.is(value, -0) ? 0 : value;
  if (typeof value !== "object" || parents.has(value) || Object.getOwnPropertySymbols(value).length ||
      (!Array.isArray(value) && ![Object.prototype, null].includes(Object.getPrototypeOf(value)))) {
    throw new TypeError("Replay fixtures must contain acyclic JSON data.");
  }
  parents.add(value);
  let result;
  if (Array.isArray(value)) {
    const keys = Object.keys(value);
    if (keys.length !== value.length || keys.some((key, index) => key !== String(index))) {
      throw new TypeError("Replay arrays must contain dense JSON data.");
    }
    result = value.map((item) => jsonSnapshot(item, parents, omitUndefined));
  } else {
    result = Object.fromEntries(Object.entries(value).filter(([, item]) => !omitUndefined || item !== undefined)
      .map(([key, item]) => [key, jsonSnapshot(item, parents, omitUndefined)]));
  }
  parents.delete(value);
  return result;
}

function requestSnapshot(request) {
  if (!object(request) || !text(request.verbId) || !Object.hasOwn(request, "args") || request.args === undefined ||
      !object(request.actor) || !text(request.actor.id) || !["user", "ai", "service", "system"].includes(request.actor.type) ||
      !object(request.context) || (request.context.tenantId !== undefined && !text(request.context.tenantId))) {
    throw new TypeError("A replay request needs a verb ID, JSON arguments, actor, and context.");
  }
  return jsonSnapshot({ verbId: request.verbId, args: request.args, actor: request.actor, context: request.context }, new Set(), false);
}

function definitions(verbs) {
  if (!Array.isArray(verbs) || verbs.length === 0) throw new TypeError("Provide a nonempty runtime manifest array.");
  const snapshot = jsonSnapshot(verbs);
  const report = validateManifest(snapshot);
  if (!report.valid) {
    const error = new TypeError("Invalid runtime manifest.");
    error.issues = report.issues;
    throw error;
  }
  return snapshot;
}

function validators(verbs) {
  const ajv = new Ajv({ allErrors: true });
  return new Map(verbs.map((verb) => [verb.id, {
    input: ajv.compile(verb.inputSchema), output: ajv.compile(verb.outputSchema),
  }]));
}

function responseStatus(response) {
  if (response?.ok === true && response.denied !== true) return "ok";
  if (response?.ok === false) return response.denied === true ? "denied" : "error";
  return null;
}

function checkResponse({ request, response, verb, checks }, issue) {
  const status = responseStatus(response);
  if (!object(response) || !status || !object(response.receipt) || !Array.isArray(response.events)) {
    issue("invalid_response", "Expected an OpenVerb response with a receipt and events.");
    return;
  }
  const receipt = response.receipt;
  for (const [field, value] of Object.entries({
    verbId: verb.id, verbVersion: verb.version, actorId: request.actor.id,
    tenantId: request.context.tenantId || "local", status,
  })) {
    if (receipt[field] !== value) issue("receipt_mismatch", "Receipt differs from execution request: " + field);
  }
  if (!checks.input(request.args)) {
    if (status !== "error") issue("invalid_input_accepted", "Schema-invalid input was not rejected.");
    if (response.events.some((event) => event?.type === "policy.allowed" || event?.type === "policy.denied")) {
      issue("invalid_input_reached_policy", "Schema-invalid input reached policy evaluation.");
    }
  }
  if (status === "ok" && (!Object.hasOwn(response, "result") || !checks.output(response.result))) {
    issue("invalid_output", "Successful result does not satisfy the output schema.");
  }
  if (status === "denied" && (!text(response.reason?.code) || !text(response.reason?.message))) {
    issue("invalid_denial", "Expected a denial code and message.");
  }
  if (status === "error" && !text(response.error)) issue("invalid_error", "Expected a runtime error message.");
}

function requireRuntime(runtime) {
  if (typeof runtime?.execute !== "function" || typeof runtime?.introspect !== "function") {
    throw new TypeError("Supply an actual OpenVerb runtime.");
  }
}

/** Record named, sequential calls to an existing runtime. */
export function createReplayRecorder({ runtime }) {
  requireRuntime(runtime);
  const verbs = definitions(runtime.introspect());
  const index = new Map(verbs.map((verb) => [verb.id, verb]));
  const entries = [];
  const names = new Set();
  let busy = false;

  return {
    async record(name, request) {
      if (!text(name) || names.has(name)) throw new TypeError("Replay names must be nonempty and unique.");
      if (busy) throw new Error("Record executions sequentially.");
      const reviewed = requestSnapshot(request);
      if (!index.has(reviewed.verbId)) throw new Error("Unknown recorded verb: " + reviewed.verbId);
      names.add(name);
      busy = true;
      try {
        const response = await runtime.execute(structuredClone(reviewed));
        entries.push({ name, request: reviewed, response: jsonSnapshot(response) });
        return response;
      } catch (error) {
        entries.push({ name, request: reviewed, response: null, captureError: error instanceof Error ? error.message : String(error) });
        throw error;
      } finally {
        busy = false;
      }
    },
    snapshot() {
      if (busy) throw new Error("Wait for the current recorded execution to finish.");
      return jsonSnapshot({ version: 1, verbs, entries });
    },
  };
}

/** Validate the recorded corpus, including its original policy and receipt evidence. */
export function validateReplayCorpus(corpus) {
  const issues = [];
  const issue = (code, message, name = null) => issues.push({ code, message, name });
  let data;
  let verbs;
  try {
    data = jsonSnapshot(corpus);
    if (!object(data) || data.version !== 1 || !Array.isArray(data.entries) || data.entries.length === 0) {
      throw new TypeError("Expected a nonempty version 1 replay corpus.");
    }
    verbs = definitions(data.verbs);
  } catch (error) {
    issue("invalid_corpus", error.message);
    return { valid: false, issues };
  }
  const index = new Map(verbs.map((verb) => [verb.id, verb]));
  const checks = validators(verbs);
  const names = new Set();
  const receipts = [];
  const events = [];
  for (const entry of data.entries) {
    let request;
    try {
      if (!object(entry) || !text(entry.name) || names.has(entry.name)) throw new TypeError("Duplicate or missing fixture name.");
      names.add(entry.name);
      request = requestSnapshot(entry.request);
      if (!index.has(request.verbId)) throw new TypeError("Unknown recorded verb: " + request.verbId);
    } catch (error) {
      issue("invalid_entry", error.message, entry?.name ?? null);
      continue;
    }
    if (text(entry.captureError)) issue("capture_failed", "An execution could not be captured as a runtime response.", entry.name);
    checkResponse({ request, response: entry.response, verb: index.get(request.verbId), checks: checks.get(request.verbId) },
      (code, message) => issue(code, message, entry.name));
    receipts.push(entry.response?.receipt);
    if (Array.isArray(entry.response?.events)) events.push(...entry.response.events);
  }
  const audit = auditPolicyEvidence({ verbs, receipts, events });
  for (const finding of audit.findings) issue(finding.code, finding.message);
  return { valid: issues.length === 0, issues };
}

function behavior(response) {
  const status = responseStatus(response);
  const result = { status, events: response.events.map(({ type, data }) => ({ type, data })) };
  if (status === "ok") {
    result.result = response.result;
    result.uiHints = response.uiHints ?? null;
  } else if (status === "denied") {
    result.reason = response.reason;
    result.upsell = response.upsell ?? null;
  } else result.error = response.error;
  return result;
}

/** Replay an entire corpus against an explicitly supplied test runtime. */
export async function replayCorpus({ corpus, runtime, allowedEffects = [], continueOnMismatch = false }) {
  requireRuntime(runtime);
  if (!Array.isArray(allowedEffects) || !allowedEffects.every(text) || typeof continueOnMismatch !== "boolean") {
    throw new TypeError("Supply an exact effect allowlist and boolean continueOnMismatch.");
  }
  const data = jsonSnapshot(corpus);
  const baseline = validateReplayCorpus(data);
  if (!baseline.valid) {
    const error = new Error("Invalid baseline replay corpus.");
    error.issues = baseline.issues;
    throw error;
  }
  const verbs = definitions(await runtime.introspect());
  const current = new Map(verbs.map((verb) => [verb.id, verb]));
  const previous = new Map(data.verbs.map((verb) => [verb.id, verb]));
  const permitted = new Set(allowedEffects);
  for (const { request } of data.entries) {
    const verb = current.get(request.verbId);
    if (!verb) throw new Error("Replay runtime is missing verb: " + request.verbId);
    const effects = new Set([...previous.get(request.verbId).effects, ...verb.effects]);
    for (const effect of effects) {
      if (!permitted.has(effect)) throw new Error("Replay effect requires explicit authorization: " + effect);
    }
  }
  const checks = validators(verbs);
  const cases = data.entries.map((entry) => ({
    name: entry.name, verbId: entry.request.verbId, status: "not_run",
    baselineVersion: previous.get(entry.request.verbId).version,
    currentVersion: current.get(entry.request.verbId).version, differences: [], response: null,
  }));
  const seen = new Set();
  for (const [index, entry] of data.entries.entries()) {
    const item = cases[index];
    const verb = current.get(item.verbId);
    const difference = (code, message) => item.differences.push({ code, message });
    try {
      const response = jsonSnapshot(await runtime.execute(structuredClone(entry.request)));
      item.response = response;
      checkResponse({ request: entry.request, response, verb, checks: checks.get(verb.id) }, difference);
      if (object(response?.receipt) && Array.isArray(response.events)) {
        for (const finding of auditPolicyEvidence({ verbs: [verb], receipts: [response.receipt], events: response.events }).findings) {
          difference(finding.code, finding.message);
        }
        if (seen.has(response.receipt.executionId)) difference("duplicate_receipt", "Replay execution reused a receipt ID.");
        seen.add(response.receipt.executionId);
      }
      if (object(response) && Array.isArray(response.events) && responseStatus(response)) {
        const expected = behavior(entry.response);
        const actual = behavior(response);
        for (const field of new Set([...Object.keys(expected), ...Object.keys(actual)])) {
          if (!isDeepStrictEqual(expected[field], actual[field])) {
            difference("behavior_changed", "Recorded behavior differs: " + field);
          }
        }
      }
    } catch (error) {
      difference("replay_failed", error instanceof Error ? error.message : String(error));
    }
    item.status = item.differences.length ? "different" : "matched";
    if (item.status === "different" && !continueOnMismatch) break;
  }
  return { ok: cases.every((item) => item.status === "matched"), cases };
}
