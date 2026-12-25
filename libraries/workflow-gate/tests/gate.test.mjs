import assert from "node:assert/strict";
import test from "node:test";
import { checkWorkflowGate } from "@openverb/workflow-gate";

const reference = { id: "69e10914-002d-4eb2-960f-662aef6cfa7a", mediaType: "text/csv",
                    byteLength: 20, sha256: "0".repeat(64) };
const baseline = {
  workflow: { status: "ok", steps: [{ step: 1, verbId: "order.read", status: "ok" }] },
  artifacts: { version: 1, entries: [{ name: "sales", reference }] },
};

test("allows named content changes while detecting media type and inventory changes", () => {
  const candidate = structuredClone(baseline);
  candidate.artifacts.entries[0].reference.sha256 = "1".repeat(64);
  assert.equal(checkWorkflowGate({ baseline, candidate }).passed, false);
  const check = () => checkWorkflowGate({ baseline, candidate, allowContentChanges: ["sales"] });
  assert.deepEqual(check(), { passed: true, failures: [] });
  candidate.artifacts.entries[0].reference.mediaType = "text/html";
  assert.equal(check().failures[0].mediaTypeChanged, true);
  candidate.artifacts.entries[0].name = "other";
  assert.deepEqual(check().failures.map(({ status }) => status), ["added", "removed"]);
});

test("rejects changed workflow outcomes, layouts, and invalid allowlists", () => {
  const candidate = structuredClone(baseline);
  candidate.workflow.status = "denied";
  candidate.workflow.steps[0].status = "denied";
  assert.equal(checkWorkflowGate({ baseline, candidate }).failures[0].kind, "workflow_step");
  candidate.workflow.steps[0].verbId = "order.update";
  assert.deepEqual(checkWorkflowGate({ baseline, candidate }).failures, [{ kind: "workflow_layout", step: 1 }]);
  assert.throws(() => checkWorkflowGate({ baseline, candidate, allowContentChanges: ["*"] }), /names/);
});
