import assert from "node:assert/strict";
import { createDiagramRuntime } from "@openverb/diagrams";
import { createRuntime } from "@openverb/runtime";
import { createReplayRecorder, validateReplayCorpus, replayCorpus } from "@openverb/replay";

const editor = { id: "editor", type: "user" };
const viewer = { id: "viewer", type: "user" };
const policy = async (verb, actor) => !verb.effects.length || actor.id === "editor"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", reasons: [], code: "EDIT_DENIED", message: "Editor required." };
const makeDiagram = (label = "Start", selectedPolicy = policy) => createDiagramRuntime({
  nodes: [{ id: "start", label }], edges: [], policy: selectedPolicy,
});
const request = (verbId, args = {}, actor = editor) => ({ verbId, args, actor, context: { tenantId: "replay-demo" } });
const recorder = createReplayRecorder({ runtime: makeDiagram() });
const fixtures = [
  ["initial", request("diagram.inspect")],
  ["denied write", request("node.add", { id: "blocked", label: "Blocked" }, viewer)],
  ["invalid input", request("node.add", { id: "bad id", label: "Bad" })],
  ["add", request("node.add", { id: "review", label: "Review" })],
  ["connect", request("edge.connect", { from: "start", to: "review" })],
  ["validate", request("diagram.validate")],
  ["export", request("diagram.export")],
  ["final", request("diagram.inspect")],
];
for (const [name, req] of fixtures) await recorder.record(name, req);
const corpus = JSON.parse(JSON.stringify(recorder.snapshot()));
assert.equal(corpus.entries.length, fixtures.length);
assert.deepEqual(validateReplayCorpus(corpus), { valid: true, issues: [] });
assert.equal(corpus.entries[1].response.denied, true);
assert.equal(corpus.entries[2].response.ok, false);
const copy = recorder.snapshot();
copy.entries[0].request.actor.id = "changed";
assert.equal(recorder.snapshot().entries[0].request.actor.id, "editor");
await assert.rejects(recorder.record("initial", fixtures[0][1]), /unique/);
await assert.rejects(recorder.record("undefined argument", request("diagram.inspect", { invalid: undefined })), /JSON/);

let invoked = 0;
const fresh = makeDiagram();
const observed = { introspect: fresh.introspect, execute: (req) => { invoked++; return fresh.execute(req); } };
await assert.rejects(replayCorpus({ corpus, runtime: observed }), /Replay effect requires explicit authorization/);
assert.equal(invoked, 0);
const matching = await replayCorpus({ corpus, runtime: observed, allowedEffects: ["diagram.edit"] });
assert.equal(matching.ok, true, JSON.stringify(matching));
assert.equal(invoked, fixtures.length);
assert.ok(matching.cases.every((item) => item.status === "matched"));
assert.notEqual(matching.cases[0].response.receipt.executionId, corpus.entries[0].response.receipt.executionId);

const divergent = await replayCorpus({ corpus, runtime: makeDiagram("Changed"), allowedEffects: ["diagram.edit"] });
assert.equal(divergent.ok, false);
assert.equal(divergent.cases[0].status, "different");
assert.ok(divergent.cases[0].differences.some((item) => item.message.includes("result")));
assert.ok(divergent.cases.slice(1).every((item) => item.status === "not_run"));
const continued = await replayCorpus({ corpus, runtime: makeDiagram("Changed"), allowedEffects: ["diagram.edit"], continueOnMismatch: true });
assert.equal(continued.cases.at(-1).status, "different");
assert.ok(continued.cases.every((item) => item.status !== "not_run"));

const changedPolicy = await replayCorpus({ corpus, runtime: makeDiagram("Start",
  async () => ({ decision: "allow", reasons: [] })), allowedEffects: ["diagram.edit"] });
assert.equal(changedPolicy.cases[1].status, "different");
assert.equal(changedPolicy.cases[2].status, "not_run");
assert.ok(changedPolicy.cases[1].differences.some((item) => item.message.includes("status")));

const duplicate = structuredClone(corpus);
duplicate.entries.push(duplicate.entries[0]);
assert.equal(validateReplayCorpus(duplicate).valid, false);
const tampered = structuredClone(corpus);
tampered.entries[0].response.receipt.actorId = "other";
assert.ok(validateReplayCorpus(tampered).issues.some((item) => item.code === "receipt_mismatch"));
await assert.rejects(replayCorpus({ corpus: tampered, runtime: observed, allowedEffects: ["diagram.edit"] }), /Invalid baseline/);
assert.equal(invoked, fixtures.length);

const failedRecorder = createReplayRecorder({ runtime: {
  introspect: fresh.introspect, execute: async () => { throw new Error("Unexpected adapter failure."); },
} });
await assert.rejects(failedRecorder.record("failed capture", request("diagram.inspect")), /Unexpected adapter failure/);
assert.ok(validateReplayCorpus(failedRecorder.snapshot()).issues.some((item) => item.code === "capture_failed"));

const concurrent = createReplayRecorder({ runtime: makeDiagram() });
const first = concurrent.record("first", request("diagram.inspect"));
await assert.rejects(concurrent.record("second", request("diagram.inspect")), /sequentially/);
await first;
assert.equal(concurrent.snapshot().entries.length, 1);

const definition = { id: "demo.echo", version: "0.1.0", summary: "Return data.", effects: [], visibility: "public", handler: "echo",
  inputSchema: { type: "object", properties: { value: { type: "number" } }, required: ["value"], additionalProperties: false },
  outputSchema: { type: "object", properties: { value: { type: "number" } }, required: ["value"], additionalProperties: false } };
function echoRuntime(verb, handler = async (_context, args) => args) {
  const config = { verbs: [verb], policy, handlers: { echo: handler } };
  return { introspect: () => [verb], execute: (req) => createRuntime(config).execute(req) };
}
const versions = createReplayRecorder({ runtime: echoRuntime(definition) });
await versions.record("echo one", request("demo.echo", { value: 1 }));
await versions.record("echo two", request("demo.echo", { value: 2 }));
const echoCorpus = versions.snapshot();
const versionReport = await replayCorpus({ corpus: echoCorpus, runtime: echoRuntime({ ...definition, version: "0.2.0" }) });
assert.equal(versionReport.ok, true);
assert.equal(versionReport.cases[0].baselineVersion, "0.1.0");
assert.equal(versionReport.cases[0].currentVersion, "0.2.0");
let changedEffectCalls = 0;
const effectRuntime = echoRuntime({ ...definition, effects: ["echo.write"] });
await assert.rejects(replayCorpus({ corpus: echoCorpus, runtime: {
  introspect: effectRuntime.introspect, execute: (req) => { changedEffectCalls++; return effectRuntime.execute(req); },
} }), /Replay effect requires explicit authorization/);
assert.equal(changedEffectCalls, 0);
const badOutput = await replayCorpus({ corpus: echoCorpus, runtime: echoRuntime(definition, async () => ({ value: "wrong" })) });
assert.equal(badOutput.ok, false);
assert.ok(badOutput.cases[0].differences.some((item) => item.code === "invalid_output"));
const raw = createRuntime({ verbs: [definition], policy, handlers: { echo: async (_context, args) => args } });
const reused = await replayCorpus({ corpus: echoCorpus, runtime: raw });
assert.ok(reused.cases[1].differences.some((item) => item.code === "duplicate_receipt"));
console.log("Verified portable recording, ordered stateful replay, failure reproduction, effect authorization, behavioral differences, version comparison, and receipt checks.");
