import { compareArtifactManifests } from "@openverb/artifact-diff";
import { compareWorkflowSummaries } from "@openverb/workflow-diff";

/** Check recorded workflow and artifact metadata without executing any actions. */
export function checkWorkflowGate({ baseline, candidate, allowContentChanges = [] }) {
  if (!Array.isArray(allowContentChanges) || Array.from(allowContentChanges).some(name =>
    typeof name !== "string" || !/^[a-z][a-z0-9-]{0,63}$/.test(name))) {
    throw new TypeError("allowContentChanges must contain artifact names.");
  }

  const allowed = new Set(allowContentChanges);
  const workflow = compareWorkflowSummaries(baseline?.workflow, candidate?.workflow);
  const artifacts = compareArtifactManifests(baseline?.artifacts, candidate?.artifacts);
  const failures = [];

  if (workflow.comparison === "layout_changed") {
    failures.push({ kind: "workflow_layout", step: workflow.firstDifferenceStep });
  } else {
    for (const { step, verbId, before, after } of workflow.changes) {
      failures.push({ kind: "workflow_step", step, verbId, before: before.status, after: after.status,
        beforeReceiptStatus: before.receiptStatus ?? null, afterReceiptStatus: after.receiptStatus ?? null });
    }
  }

  for (const change of artifacts.changes) {
    if (change.status === "changed" && !change.mediaTypeChanged && allowed.has(change.name)) continue;
    failures.push({ kind: "artifact", name: change.name, status: change.status,
      ...(change.status === "changed" && { mediaTypeChanged: change.mediaTypeChanged }) });
  }

  return { passed: failures.length === 0, failures };
}
