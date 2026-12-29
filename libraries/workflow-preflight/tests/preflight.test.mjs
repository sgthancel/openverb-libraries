import assert from "node:assert/strict";
import test from "node:test";
import { preflightWorkflow } from "@openverb/workflow-preflight";

const schema = { type: "object", properties: { value: { type: "integer" } },
                 required: ["value"], additionalProperties: false };
const definitions = [{
  id: "item.write", version: "0.1.0", summary: "Write item", inputSchema: schema, outputSchema: schema,
  effects: ["item.write"], visibility: "public", handler: "write",
}];
const action = { verb: "item.write", params: { value: 1 } };
const input = { definitions, document: { version: "1.0", actions: [action] } };

test("reports independent schema, input and permission failures after an earlier valid action", async () => {
  const { valid, steps, diagnostics } = await preflightWorkflow({ ...input, document: {
    ...input.document, actions: [action, { ...action, params: { value: "wrong" } },
      { ...action, params: { value: "${inputs.missing}" } }],
  } });
  assert.equal(valid, false);
  assert.deepEqual(steps.map(step => step.status), ["ready", "error", "error"]);
  assert.match(diagnostics[0].message, /validation/i);
  assert.match(diagnostics[1].message, /Unresolved/);
  const blocked = await preflightWorkflow({ ...input, document: { ...input.document, permissions: [] } });
  assert.equal(blocked.steps[0].status, "blocked");
});

test("uses the runner's global checks for unknown verbs, missing libraries and forward references", async () => {
  for (const [document, expected] of [
    [{ ...input.document, actions: [{ verb: "item.missing" }] }, /Unknown runtime verb/],
    [{ ...input.document, requires: { libraries: ["missing"] } }, /unavailable/],
    [{ ...input.document, actions: [{ ...action, params: { value: "${later.value}" } }, { ...action, returns: "later" }] },
     /forward variable/],
  ]) {
    const result = await preflightWorkflow({ definitions, document });
    assert.equal(result.valid, false);
    assert.match(result.diagnostics[0].message, expected);
  }
});

test("resolves an input default in a YAML document", async () => {
  const yaml = [
    'version: "1.0"', 'inputs:', '  value: {type: integer, default: 7}',
    'actions:', '  - verb: item.write', '    params: {value: "${inputs.value}"}',
  ].join("\n");
  const result = await preflightWorkflow({ definitions, document: yaml });
  assert.equal(result.valid, true);
  assert.deepEqual(result.steps[0].action.params, { value: 7 });
});
