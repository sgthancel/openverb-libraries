import assert from "node:assert/strict";
import test from "node:test";
import { compareWorkflowSummaries as compare } from "@openverb/workflow-diff";

const ok = { status: "ok", steps: [
  { step: 1, verbId: "record.write", status: "ok", receiptStatus: "ok", receiptId: "before" },
  { step: 2, verbId: "record.read", status: "ok" },
] };
const denied = { status: "denied", steps: [
  { step: 1, verbId: "record.write", status: "denied", receiptStatus: "denied", receiptId: "after" },
  { step: 2, verbId: "record.read", status: "not_run" },
] };

test("reports only changed steps with both receipt references", () => {
  const result = compare(ok, denied);
  assert.equal(result.comparison, "changed");
  assert.deepEqual(result.changes.map(change => change.step), [1, 2]);
  assert.equal(result.changes[0].before.receiptId, "before");
  assert.equal(result.changes[0].after.receiptId, "after");
  assert.equal(result.changes[1].after.status, "not_run");
});

test("ignores fresh receipt IDs, stops on layout changes, and rejects unfinished summaries", () => {
  const fresh = structuredClone(ok);
  fresh.steps[0].receiptId = "fresh";
  assert.equal(compare(ok, fresh).comparison, "unchanged");
  fresh.steps[1].verbId = "record.list";
  assert.deepEqual(compare(ok, fresh), { comparison: "layout_changed", firstDifferenceStep: 2 });
  assert.throws(() => compare(ok, { status: "paused" }), /finished/);
  assert.throws(() => compare(ok, { ...denied, status: "ok" }), /disagrees/);
});
