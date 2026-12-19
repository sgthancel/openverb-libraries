import assert from "node:assert/strict";
import { createDiagramRuntime, loadDiagramVerbs } from "@openverb/diagrams";
import { createRuntime } from "@openverb/runtime";
import { runWorkflow, createWorkflowRuntime } from "@openverb/workflows";

const actor = { id: "editor", type: "user" };
const policy = async (verb, actor) => !verb.effects.length || actor.id === "editor"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", reasons: [], code: "EDIT_DENIED", message: "Editor required." };
const runtime = createDiagramRuntime({ nodes: [{ id: "start", label: "Start" }], edges: [], policy });
const document = [
  'version: "1.0"',
  'requires:',
  '  libraries: ["@openverb/diagrams"]',
  'permissions: [diagram.edit]',
  'inputs:',
  '  node_id: {type: string, default: review}',
  '  label: {type: string, default: Review}',
  '  skip: {type: boolean, default: false}',
  'actions:',
  '  - verb: diagram.inspect',
  '    returns: initial',
  '  - verb: node.add',
  '    condition: "${inputs.skip}"',
  '    params: {id: skipped, label: "Never added"}',
  '    returns: omitted',
  '  - verb: node.add',
  '    condition: "${initial.nodes.length} > 0"',
  '    params: {id: "${inputs.node_id}", label: "Step: ${inputs.label}"}',
  '    returns: added',
  '  - verb: edge.connect',
  '    params: {from: "${initial.nodes.0.id}", to: "${step_returns.added.node.id}"}',
  '    returns: connection',
  '  - verb: diagram.validate',
  '    returns: validation',
  '  - verb: diagram.export',
  '    condition: "${validation.valid} === true"',
  '    returns: diagram',
].join("\n");

const options = { runtime, actor, context: { tenantId: "workflow-demo" }, availableLibraries: ["@openverb/diagrams"] };
const result = await runWorkflow({ ...options, document, inputs: { label: "Approve" } });
assert.equal(result.status, "ok", JSON.stringify(result));
assert.deepEqual(result.steps.map((step) => step.status), ["ok", "skipped", "ok", "ok", "ok", "ok"]);
assert.equal(result.steps[1].receipt, null);
assert.equal(Object.hasOwn(result.outputs, "omitted"), false);
assert.deepEqual(result.outputs.added, { node: { id: "review", label: "Step: Approve" } });
assert.deepEqual(result.outputs.connection, { edge: { from: "start", to: "review", label: "" } });
assert.equal(result.outputs.validation.valid, true);
assert.match(result.outputs.diagram.dot, /n0 -> n1/);
const receipts = result.steps.filter((step) => step.receipt).map((step) => step.receipt);
assert.equal(new Set(receipts.map((receipt) => receipt.executionId)).size, 5);

const write = { verb: "node.add", params: { id: "late", label: "Late" }, returns: "late" };
const inspect = { verb: "diagram.inspect", returns: "snapshot" };
const denied = await runWorkflow({ ...options, actor: { ...actor, id: "viewer" },
  document: { version: "1.0", permissions: ["diagram.*"], actions: [inspect, write, { verb: "diagram.validate" }] } });
assert.equal(denied.status, "denied");
assert.equal(denied.steps[1].code, "EDIT_DENIED");
assert.equal(denied.steps[1].receipt.status, "denied");
assert.equal(denied.steps[2].status, "not_run");
const blocked = await runWorkflow({ ...options, document: { version: "1.0", permissions: [], actions: [write, inspect] } });
assert.equal(blocked.status, "blocked");
assert.equal(blocked.steps[0].receipt, null);
assert.equal(blocked.steps[1].status, "not_run");
const invalid = await runWorkflow({ ...options, document: { version: "1.0", actions: [
  { verb: "node.add", params: { id: "bad id", label: "Bad" } }, inspect,
] } });
assert.equal(invalid.status, "error");
assert.match(invalid.steps[0].error, /Input schema validation failed/);
assert.equal(invalid.steps[1].status, "not_run");

for (const actions of [
  [write, { verb: "unknown.verb" }],
  [write, { verb: "diagram.inspect", returns: "late" }],
  [write, { ...inspect, condition: "true || false" }],
  [write, { ...inspect, condition: "1e999" }],
  [write, { verb: "node.add", params: { id: "${future.node.id}", label: "Invalid" } }],
  [write, { verb: "node.add", params: { id: "${inputs.__proto__}", label: "Invalid" } }],
]) {
  await assert.rejects(runWorkflow({ ...options, document: { version: "1.0", actions } }));
}
await assert.rejects(runWorkflow({ ...options, document, availableLibraries: [] }), /Required library/);
const state = await runWorkflow({ ...options, document: { version: "1.0", actions: [inspect] } });
assert.deepEqual(state.outputs.snapshot.nodes.map((node) => node.id), ["start", "review"]);

const verbs = [{ id: "demo.echo", version: "0.1.0", summary: "Return data.", effects: [], visibility: "public", handler: "echo",
  inputSchema: { type: "object", properties: { data: {} }, required: ["data"], additionalProperties: false },
  outputSchema: { type: "object", properties: { data: {} }, required: ["data"], additionalProperties: false } }];
const config = { verbs, policy, handlers: { echo: async (_context, args) => ({ data: args.data }) } };
const echoDocument = { version: "1.0", actions: [
  { verb: "demo.echo", params: { data: [1, { value: 2 }] }, returns: "first" },
  { verb: "demo.echo", params: { data: "${first.data}" }, returns: "second" },
  { verb: "demo.echo", condition: '!${inputs.skip}', params: { data: "${step_returns.second.data.1.value}" }, returns: "third" },
] };
const echo = await runWorkflow({ document: echoDocument, actor, inputs: { skip: false }, runtime: createWorkflowRuntime(config) });
assert.equal(echo.status, "ok", JSON.stringify(echo));
assert.deepEqual(echo.outputs.second, echo.outputs.first);
assert.deepEqual(echo.outputs.third, { data: 2 });
const duplicated = await runWorkflow({ document: echoDocument, actor, inputs: { skip: false }, runtime: createRuntime(config) });
assert.equal(duplicated.status, "error");
assert.match(duplicated.steps[1].error, /duplicate/);
assert.equal(duplicated.steps[2].status, "not_run");

const incorrect = createWorkflowRuntime({ ...config, handlers: { echo: async () => ({ wrong: true }) } });
const badOutput = await runWorkflow({ document: echoDocument, actor, runtime: incorrect });
assert.equal(badOutput.status, "error");
assert.match(badOutput.steps[0].error, /Output schema validation failed/);
assert.equal(badOutput.steps[0].receipt.status, "ok");
assert.equal(badOutput.steps[1].status, "not_run");
assert.deepEqual(badOutput.outputs, {});
assert.ok(loadDiagramVerbs().some((verb) => verb.id === "diagram.export"));
console.log("Verified .ov parsing, ordered execution, typed variable chaining, condition skipping, permissions, denial, receipts, and failure reporting.");
