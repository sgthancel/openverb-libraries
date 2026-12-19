import assert from "node:assert/strict";
import { createDiagramRuntime, loadDiagramVerbs } from "@openverb/diagrams";
import { createRuntime } from "@openverb/runtime";
import { runConformance } from "@openverb/conformance";

const verbs = loadDiagramVerbs();
const actor = { id: "editor", type: "user" };
const policy = async (verb, actor) => !verb.effects.length || actor.id === "editor"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", reasons: [], code: "EDIT_DENIED", message: "Editor required." };
const start = { id: "start", label: "Start" };
const end = { id: "end", label: "End" };
const edge = { from: "start", to: "end", label: "" };
const runtime = createDiagramRuntime({ nodes: [start], edges: [], policy });
const fixture = (name, verbId, args, expect, identity = actor) => ({
  name, request: { verbId, args, actor: identity, context: { tenantId: "conformance-demo" } }, expect,
});
const inspect = (name, nodes, edges) => fixture(name, "diagram.inspect", {}, { status: "ok", result: { nodes, edges } });
const fixtures = [
  inspect("initial", [start], []),
  fixture("denied editor action", "node.add", end, { status: "denied", code: "EDIT_DENIED" }, { ...actor, id: "viewer" }),
  inspect("denied action preserved state", [start], []),
  fixture("invalid input", "node.add", { id: "bad id", label: "Invalid" }, { status: "error", messageIncludes: "Input validation failed" }),
  inspect("invalid action preserved state", [start], []),
  fixture("add node", "node.add", end, { status: "ok", result: { node: end } }),
  fixture("connect", "edge.connect", { from: "start", to: "end" }, { status: "ok", result: { edge } }),
  fixture("validate", "diagram.validate", {}, { status: "ok", result: { valid: true, issues: [] } }),
  fixture("export", "diagram.export", {}, { status: "ok", checkResult: (result) =>
    result.format === "dot" && result.dot.includes('label="Start"') && result.dot.includes('label="End"') && result.dot.includes("n0 -> n1") }),
  inspect("final state", [start, end], [edge]),
];
const report = await runConformance({ verbs, runtime, fixtures, handlerIds: verbs.map((verb) => verb.handler) });
assert.equal(report.ok, true, JSON.stringify(report));
assert.equal(report.cases.length, fixtures.length);
assert.equal(report.coverage.length, verbs.length);
assert.ok(report.coverage.every((entry) => entry.status === "covered"));

await assert.rejects(runConformance({ verbs, runtime, fixtures: [fixtures[0], fixtures[0]] }), /unique/);
await assert.rejects(runConformance({ verbs, runtime, fixtures: [{ ...fixtures[0], expect: { status: "ok" } }] }), /expectation/);
const partial = await runConformance({ verbs, runtime, fixtures: [inspect("wrong expected state", [], [])],
  handlerIds: ["unknown/handler"] });
assert.equal(partial.ok, false);
assert.ok(partial.cases[0].issues.some((issue) => issue.code === "unexpected_result"));
assert.ok(partial.issues.some((issue) => issue.code === "missing_success_fixture"));
assert.ok(partial.issues.some((issue) => issue.code === "missing_handler"));
assert.ok(partial.issues.some((issue) => issue.code === "undeclared_handler"));

const read = verbs.find((verb) => verb.id === "diagram.inspect");
const raw = createRuntime({ verbs: [read], policy, handlers: { [read.handler]: async () => ({ nodes: [start], edges: [] }) } });
const repeated = await runConformance({ verbs: [read], runtime: raw, fixtures: [
  inspect("raw first", [start], []), inspect("raw second", [start], []),
] });
assert.equal(repeated.ok, false);
assert.ok(repeated.cases[1].issues.some((issue) => issue.code === "duplicate_receipt_id"));

const unsupported = Object.fromEntries(verbs.filter((verb) => verb.id !== read.id).map((verb) => [verb.id, "Read-only adapter."]));
const readOnly = createRuntime({ verbs: [read], policy, handlers: { [read.handler]: async () => ({ nodes: [start], edges: [] }) } });
const coverage = await runConformance({ verbs, runtime: readOnly, unsupported, fixtures: [inspect("read-only", [start], [])] });
assert.equal(coverage.ok, true);
assert.equal(coverage.coverage.filter((verb) => verb.status === "unsupported").length, verbs.length - 1);

const invalidOutput = createRuntime({ verbs: [read], policy, handlers: { [read.handler]: async () => ({ nodes: "wrong", edges: [] }) } });
const outputReport = await runConformance({ verbs: [read], runtime: invalidOutput, fixtures: [
  fixture("malformed result", read.id, {}, { status: "ok", result: { nodes: "wrong", edges: [] } }),
] });
assert.equal(outputReport.ok, false);
assert.ok(outputReport.cases[0].issues.some((issue) => issue.code === "invalid_output"));

await assert.rejects(runConformance({ verbs: [], runtime, fixtures: [] }), /Supply runtime definitions/);
const extra = await runConformance({ verbs: [read], runtime, fixtures: [] });
assert.ok(extra.issues.some((issue) => issue.code === "undeclared_verb"));
const exposedUnsupported = await runConformance({ verbs, runtime, unsupported, fixtures: [] });
assert.ok(exposedUnsupported.issues.some((issue) => issue.code === "unsupported_exposed"));
const mismatch = await runConformance({ verbs: [{ ...read, version: "0.9.0" }], runtime: readOnly, fixtures: [] });
assert.equal(mismatch.ok, false);
assert.ok(mismatch.issues.some((issue) => issue.code === "definition_mismatch"));
console.log("Verified real adapter coverage, results, denial and invalid-input behavior, schemas, receipts, and conformance failure detection.");
