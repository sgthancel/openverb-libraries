import assert from "node:assert/strict";
import { createWorkflowRuntime, runWorkflow } from "@openverb/workflows";
import { createActionPlan } from "@openverb/action-plan";
import { preflightWorkflow } from "@openverb/workflow-preflight";

const schema = { type: "object", properties: { count: { type: "integer" } },
                 required: ["count"], additionalProperties: false };
const definitions = ["read", "save", "publish"].map(name => ({
  id: "stock." + name, version: "0.1.0", summary: name, inputSchema: schema, outputSchema: schema,
  effects: name === "publish" ? ["stock.publish"] : [], visibility: "public", handler: name,
}));
let calls = 0;
const call = async (_context, args) => { calls++; return args; };
const runtime = createWorkflowRuntime({
  verbs: definitions, handlers: { read: call, save: call, publish: call },
  policy: async () => ({ decision: "allow", reasons: [] }),
});
const document = {
  version: "1.0", requires: { libraries: ["inventory@1"] }, permissions: ["stock.publish"],
  inputs: { count: { type: "integer", default: 3 } },
  actions: [
    { verb: "stock.read", params: { count: "${inputs.count}" }, returns: "stock" },
    { verb: "stock.save", params: { count: "${stock.count}" }, returns: "saved" },
    { verb: "stock.publish", params: { count: "${inputs.count}" }, condition: "false" },
  ],
};
const host = { document, availableLibraries: ["inventory@1"] };
const preview = await preflightWorkflow({ ...host, definitions: runtime.introspect() });
assert.equal(preview.valid, true);
assert.deepEqual(preview.steps.map(step => step.status), ["ready", "deferred", "skipped"]);
const review = createActionPlan({
  definitions: runtime.introspect(),
  actions: preview.steps.filter(step => step.status === "ready").map(step => step.action),
});
assert.deepEqual(review.steps.map(step => step.args), [{ count: 3 }]);
assert.equal(calls, 0);

const report = await runWorkflow({ ...host, runtime, actor: { id: "operator", type: "user" } });
assert.equal(report.status, "ok");
assert.deepEqual(report.outputs.saved, { count: 3 });
assert.deepEqual(report.steps.map(step => step.status), ["ok", "ok", "skipped"]);
assert.equal(calls, 2);
console.log("Workflows and Action Plan agreed with preflight. No handler ran until execution.");
