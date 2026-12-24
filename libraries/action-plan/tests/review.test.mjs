import assert from "node:assert/strict";
import test from "node:test";
import { createActionPlan } from "@openverb/action-plan";

const definitions = [{
  id: "record.write", version: "1.0.0", effects: ["record.write"], requires_confirmation: true,
  inputSchema: { type: "object", properties: { quantity: { type: "integer" }, target: { type: "string" } },
                 required: ["quantity", "target"], additionalProperties: false },
}];

test("copies the exact review arguments and uses declared effects and approval flags", () => {
  const params = { quantity: 2, target: "warehouse" };
  const { steps } = createActionPlan({ definitions, actions: [{ verb: "record.write", params }] });
  params.quantity = 99;
  assert.deepEqual(steps[0], {
    step: 1, verbId: "record.write", version: "1.0.0", args: { quantity: 2, target: "warehouse" },
    effects: ["record.write"], requiresConfirmation: true,
  });
  assert.throws(() => { steps[0].args.quantity = 3; }, TypeError);
});

test("rejects incomplete, ambiguous and unresolved proposals", () => {
  const review = action => createActionPlan({ definitions, actions: [action] });
  assert.throws(() => review({ verb: "record.missing", params: {} }), /Unknown verb/);
  assert.throws(() => review({ verb: "record.write", params: { quantity: "2", target: "warehouse" } }), /Invalid arguments/);
  assert.throws(() => review({ verb: "record.write", params: { quantity: 2, target: "${input.target}" } }), /Resolve/);
  assert.throws(() => review({ verb: "record.write", params: {}, condition: "true" }), /only a verb/);
  assert.throws(() => createActionPlan({ definitions: [...definitions, ...definitions], actions: [{}] }), /unique/);
});
