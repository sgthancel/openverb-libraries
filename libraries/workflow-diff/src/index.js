const outcomes = new Set(["ok", "denied", "blocked", "error"]);
const stepStatuses = new Set([...outcomes, "skipped", "not_run"]);
const receiptStatuses = new Set(["ok", "denied", "error"]);
const identifier = value => typeof value === "string" && /^[a-z0-9_.:-]{1,256}$/i.test(value);

function inspect(summary) {
  if (!outcomes.has(summary?.status) || !Array.isArray(summary.steps)) {
    throw new TypeError("Expected a finished Workflow Report summary.");
  }
  let outcome = "ok";
  const steps = Array.from(summary.steps, (step, index) => {
    if (step?.step !== index + 1 || !identifier(step.verbId) || !stepStatuses.has(step.status)) {
      throw new TypeError("Invalid summary step " + (index + 1));
    }
    if ((outcome !== "ok") !== (step.status === "not_run")) {
      throw new TypeError("Invalid step order at " + (index + 1));
    }
    if (outcomes.has(step.status)) outcome = step.status;
    const evidence = { status: step.status };
    if (Object.hasOwn(step, "receiptId") || Object.hasOwn(step, "receiptStatus")) {
      const compatibleStatus = step.status === step.receiptStatus || step.status === "error";
      if (!identifier(step.receiptId) || !receiptStatuses.has(step.receiptStatus) || !compatibleStatus) {
        throw new TypeError("Invalid receipt metadata at step " + (index + 1));
      }
      evidence.receiptId = step.receiptId;
      evidence.receiptStatus = step.receiptStatus;
    }
    return { verbId: step.verbId, evidence };
  });
  if (outcome !== summary.status) throw new TypeError("Summary outcome disagrees with its steps.");
  return steps;
}

/** Compare completed summaries of the same ordered verb layout. */
export function compareWorkflowSummaries(baseline, candidate) {
  const left = inspect(baseline);
  const right = inspect(candidate);
  const mismatch = left.findIndex((step, index) => step.verbId !== right[index]?.verbId);
  if (mismatch !== -1 || left.length !== right.length) {
    return { comparison: "layout_changed", firstDifferenceStep: mismatch === -1 ? left.length + 1 : mismatch + 1 };
  }

  const changes = [];
  for (const [index, { verbId, evidence: before }] of left.entries()) {
    const after = right[index].evidence;
    if (before.status !== after.status || before.receiptStatus !== after.receiptStatus) {
      changes.push({ step: index + 1, verbId, before, after });
    }
  }
  return {
    comparison: changes.length ? "changed" : "unchanged",
    baselineStatus: baseline.status,
    candidateStatus: candidate.status,
    changes,
  };
}
