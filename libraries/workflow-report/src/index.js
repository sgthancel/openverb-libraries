const outcomes = new Set(["ok", "denied", "blocked", "error"]);
const stepStatuses = ["ok", "denied", "blocked", "error", "skipped", "not_run"];
const checkpointStates = new Set(["paused", "in_progress", "conflict", "unauthorized", "uncertain"]);
const receiptStatus = new Set(["ok", "denied", "error"]);
const identifier = value => typeof value === "string" && /^[a-z0-9_.:-]{1,256}$/i.test(value);

function completed(report) {
  if (!outcomes.has(report?.status) || !Array.isArray(report.steps)) {
    throw new TypeError("Expected a Workflows result.");
  }

  const counts = Object.fromEntries(stepStatuses.map(status => [status, 0]));
  const seen = new Set();
  let stoppedAt = null;
  const steps = Array.from(report.steps, (step, index) => {
    if (step?.index !== index || !identifier(step.verbId) || !stepStatuses.includes(step.status)) {
      throw new TypeError("Invalid workflow step at position " + (index + 1));
    }
    if (stoppedAt !== null ? step.status !== "not_run" : step.status === "not_run") {
      throw new TypeError("Workflow step order does not match the stopping point.");
    }
    const entry = { step: index + 1, verbId: step.verbId, status: step.status };
    counts[step.status]++;
    if (["denied", "blocked", "error"].includes(step.status)) stoppedAt = entry;
    const receipt = step.receipt;
    // A runner error can itself be caused by a malformed or duplicate receipt.
    if (["ok", "denied", "error"].includes(step.status) && receipt?.verbId === step.verbId &&
        receiptStatus.has(receipt.status) && (step.status === "error" || receipt.status === step.status) &&
        identifier(receipt.executionId) && !seen.has(receipt.executionId)) {
      entry.receiptId = receipt.executionId;
      entry.receiptStatus = receipt.status;
      seen.add(receipt.executionId);
    }
    return entry;
  });
  if (report.status !== (stoppedAt?.status ?? "ok")) throw new TypeError("Workflow outcome disagrees with its steps.");
  return { status: report.status, counts, stoppedAt, steps };
}

/** Copy status and receipt references from Workflows or Checkpoints. */
export function summarizeWorkflow(result) {
  if (outcomes.has(result?.status)) return completed(result);
  if (result?.status === "finished") return completed(result.report);
  if (!checkpointStates.has(result?.status)) throw new TypeError("Expected a Workflows or Checkpoints result.");
  const summary = { status: result.status };
  if (Object.hasOwn(result, "completedActions")) {
    if (!Number.isSafeInteger(result.completedActions) || result.completedActions < 0) {
      throw new TypeError("Invalid completed action count.");
    }
    summary.completedActions = result.completedActions;
  }
  return summary;
}
