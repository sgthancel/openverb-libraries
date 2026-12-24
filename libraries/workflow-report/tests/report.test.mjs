import assert from "node:assert/strict";
import test from "node:test";
import { summarizeWorkflow } from "@openverb/workflow-report";

test("identifies the stopping point and keeps receipt references without payloads", () => {
  const summary = summarizeWorkflow({ status: "finished", report: {
    status: "error", outputs: { token: "private" }, steps: [
      { index: 0, verbId: "file.read", status: "ok", result: "private",
        receipt: { executionId: "r-1", verbId: "file.read", status: "ok", actorId: "private" } },
      { index: 1, verbId: "file.write", status: "error", error: "private",
        receipt: { executionId: "r-2", verbId: "file.write", status: "ok" } },
      { index: 2, verbId: "file.verify", status: "not_run", receipt: null },
    ],
  } });
  assert.equal(summary.stoppedAt.step, 2);
  assert.equal(summary.stoppedAt.receiptStatus, "ok");
  assert.equal(summary.steps[0].receiptId, "r-1");
  assert.equal(summary.counts.not_run, 1);
  assert.doesNotMatch(JSON.stringify(summary), /private/);
});

test("summarizes intermediate checkpoint results and rejects inconsistent reports", () => {
  assert.deepEqual(summarizeWorkflow({ status: "paused", completedActions: 1 }),
                   { status: "paused", completedActions: 1 });
  assert.deepEqual(summarizeWorkflow({ status: "uncertain" }), { status: "uncertain" });
  assert.throws(() => summarizeWorkflow({ status: "paused", completedActions: -1 }), /count/);
  assert.throws(() => summarizeWorkflow({ status: "ok", steps: [
    { index: 0, verbId: "file.write", status: "blocked" },
  ] }), /disagrees/);
});
