import { isDeepStrictEqual } from "node:util";
import Ajv from "ajv";
import { validateManifest } from "@openverb/manifest-validator";

const text = (value) => typeof value === "string" && value.trim() !== "";
const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const introspectedFields = ["id", "version", "summary", "inputSchema", "outputSchema", "effects", "visibility", "handler"];

function checkFixture(fixture, declared, unsupported, names) {
  if (!object(fixture) || !text(fixture.name) || names.has(fixture.name)) {
    throw new TypeError("Fixture names must be nonempty and unique.");
  }
  names.add(fixture.name);
  const { request, expect } = fixture;
  if (!object(request) || !declared.has(request.verbId) || unsupported.has(request.verbId) ||
      !Object.hasOwn(request, "args") || !object(request.actor) || !text(request.actor.id) ||
      !["user", "ai", "service", "system"].includes(request.actor.type) || !object(request.context)) {
    throw new TypeError("Fixture " + fixture.name + " requires a request for a supported verb.");
  }
  if (!object(expect) || !["ok", "denied", "error"].includes(expect.status) ||
      (expect.status === "ok" && !Object.hasOwn(expect, "result") && typeof expect.checkResult !== "function") ||
      (expect.status === "denied" && !text(expect.code)) ||
      (expect.status === "error" && !text(expect.messageIncludes)) ||
      (expect.checkResult !== undefined && typeof expect.checkResult !== "function") ||
      (fixture.verify !== undefined && typeof fixture.verify !== "function")) {
    throw new TypeError("Fixture " + fixture.name + " requires an explicit outcome expectation.");
  }
}

function checkReceipt(response, request, verb, status, ids, issue) {
  const receipt = response.receipt;
  if (!object(receipt)) {
    issue("missing_receipt", "The execution did not return a receipt.");
    return;
  }
  if (!text(receipt.executionId)) issue("invalid_receipt_id", "Missing execution ID.");
  else {
    if (ids.has(receipt.executionId)) issue("duplicate_receipt_id", "Execution ID was reused.");
    ids.add(receipt.executionId);
  }
  const fields = { verbId: verb.id, verbVersion: verb.version, actorId: request.actor.id,
    tenantId: request.context.tenantId || "local", status };
  for (const [key, value] of Object.entries(fields)) {
    if (receipt[key] !== value) issue("receipt_mismatch", "Receipt field differs: " + key);
  }
  if (!Number.isFinite(Date.parse(receipt.timestamp)) ||
      !Number.isSafeInteger(receipt.durationMs) || receipt.durationMs < 0) {
    issue("invalid_receipt_metadata", "Expected a timestamp and nonnegative integer duration.");
  }
  if (!Array.isArray(response.events)) issue("missing_events", "Expected an events array.");
  else {
    if (response.events.some((event) => !object(event) || event.executionId !== receipt.executionId)) {
      issue("event_receipt_mismatch", "An event does not belong to the execution receipt.");
    }
    const decisions = response.events.filter((event) => event?.type === "policy.allowed" || event?.type === "policy.denied");
    if (status === "ok" || status === "denied") {
      const type = status === "ok" ? "policy.allowed" : "policy.denied";
      if (decisions.length !== 1 || decisions[0].type !== type || decisions[0].data?.verbId !== verb.id) {
        issue("policy_event_mismatch", "Expected exactly one matching policy decision event.");
      }
    }
  }
}

/** Run explicit fixtures against the application's actual runtime and report coverage. */
export async function runConformance({ verbs, runtime, fixtures, unsupported = {}, handlerIds }) {
  if (!Array.isArray(verbs) || verbs.length === 0 || !Array.isArray(fixtures) || !object(unsupported) ||
      typeof runtime?.execute !== "function" || typeof runtime?.introspect !== "function") {
    throw new TypeError("Supply runtime definitions, an actual runtime, and execution fixtures.");
  }
  const manifest = validateManifest(verbs);
  if (!manifest.valid) {
    const error = new Error("Invalid declared runtime manifest.");
    error.issues = manifest.issues;
    throw error;
  }
  const declared = new Map(verbs.map((verb) => [verb.id, structuredClone(verb)]));
  const unavailable = new Map(Object.entries(unsupported));
  for (const [id, reason] of unavailable) {
    if (!declared.has(id) || !text(reason)) throw new TypeError("Unsupported entries require a declared ID and reason.");
  }
  const names = new Set();
  for (const fixture of fixtures) checkFixture(fixture, declared, unavailable, names);

  const issues = [];
  const cases = [];
  const issue = (code, message, verbId = null) => issues.push({ code, message, verbId });
  const actual = await runtime.introspect();
  const introspection = validateManifest(actual);
  if (!Array.isArray(actual) || !introspection.valid) {
    issue("invalid_introspection", "Runtime must expose a valid array of verb definitions.");
  }
  const exposed = new Map(Array.isArray(actual) ? actual.filter(object).map((verb) => [verb.id, verb]) : []);
  for (const [id, verb] of declared) {
    if (unavailable.has(id)) {
      if (exposed.has(id)) issue("unsupported_exposed", "Unsupported verb is exposed by runtime.", id);
      continue;
    }
    if (!exposed.has(id)) issue("missing_verb", "Supported verb is missing from runtime.", id);
    else {
      for (const field of introspectedFields) {
        if (!isDeepStrictEqual(verb[field], exposed.get(id)[field])) {
          issue("definition_mismatch", "Runtime definition differs in " + field + ".", id);
        }
      }
    }
  }
  for (const id of exposed.keys()) {
    if (!declared.has(id)) issue("undeclared_verb", "Runtime exposes an undeclared verb.", id);
  }
  if (handlerIds !== undefined) {
    if (!Array.isArray(handlerIds) || !handlerIds.every(text) || new Set(handlerIds).size !== handlerIds.length) {
      throw new TypeError("handlerIds must contain unique handler names.");
    }
    const required = new Set([...declared.values()].filter((verb) => !unavailable.has(verb.id)).map((verb) => verb.handler));
    const registered = new Set(handlerIds);
    for (const handler of required) {
      if (!registered.has(handler)) issue("missing_handler", "Missing handler: " + handler);
    }
    for (const handler of registered) {
      if (!required.has(handler)) issue("undeclared_handler", "Undeclared handler: " + handler);
    }
  }

  const ajv = new Ajv({ allErrors: true });
  const schemas = new Map([...declared.values()].map((verb) => [verb.id, {
    input: ajv.compile(verb.inputSchema), output: ajv.compile(verb.outputSchema),
  }]));
  const receiptIds = new Set();
  const covered = new Set();
  for (const fixture of fixtures) {
    const request = structuredClone(fixture.request);
    const expected = fixture.expect;
    const id = request.verbId;
    const verb = declared.get(id);
    const validators = schemas.get(id);
    const problems = [];
    const fail = (code, message) => problems.push({ code, message });
    const validInput = validators.input(request.args);
    try {
      // The runtime can mutate request.context; retain the fixture for receipt checks.
      const response = await runtime.execute(structuredClone(request));
      const status = response?.ok === true ? "ok"
        : response?.ok === false && response.denied === true ? "denied"
          : response?.ok === false ? "error" : null;
      if (status !== expected.status) fail("unexpected_status", "Expected " + expected.status + ", received " + status + ".");
      if (!object(response)) fail("invalid_response", "Expected an execution response object.");
      else {
        checkReceipt(response, request, verb, status, receiptIds, fail);
        if (!validInput) {
          if (status !== "error") fail("invalid_input_accepted", "Schema-invalid input did not fail.");
          if (response.events?.some?.((event) => event?.type === "policy.allowed" || event?.type === "policy.denied")) {
            fail("invalid_input_reached_policy", "Schema-invalid input reached policy evaluation.");
          }
        }
        if (status === "ok") {
          if (!validators.output(response.result)) {
            fail("invalid_output", ajv.errorsText(validators.output.errors));
          }
          if (Object.hasOwn(expected, "result") && !isDeepStrictEqual(response.result, expected.result)) {
            fail("unexpected_result", "Result differs from the expected value.");
          }
          if (expected.checkResult && await expected.checkResult(response.result) !== true) {
            fail("result_check_failed", "Custom result check must return true.");
          }
        } else if (status === "denied" && response.reason?.code !== expected.code) {
          fail("unexpected_denial", "Denial code differs from the expected value.");
        } else if (status === "error" &&
            (typeof response.error !== "string" || !response.error.includes(expected.messageIncludes))) {
          fail("unexpected_error", "Error did not contain the expected message.");
        }
        if (fixture.verify && await fixture.verify(response) !== true) {
          fail("verification_failed", "Fixture verification must return true.");
        }
      }
    } catch (error) {
      fail("execution_or_assertion_threw", error instanceof Error ? error.message : String(error));
    }
    if (!problems.length && expected.status === "ok") covered.add(id);
    cases.push({ name: fixture.name, verbId: id, passed: problems.length === 0, issues: problems });
  }
  const coverage = [...declared.keys()].map((id) => {
    if (unavailable.has(id)) return { verbId: id, status: "unsupported", reason: unavailable.get(id) };
    if (covered.has(id)) return { verbId: id, status: "covered" };
    issue("missing_success_fixture", "No passing successful execution fixture.", id);
    return { verbId: id, status: "uncovered" };
  });
  return { ok: issues.length === 0 && cases.every((test) => test.passed), issues, cases, coverage };
}
