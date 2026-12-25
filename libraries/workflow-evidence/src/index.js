import { createArtifactManifest } from "@openverb/artifact-manifest";
import { exportReceiptsCsv } from "@openverb/receipt-export";
import { summarizeWorkflow } from "@openverb/workflow-report";

/** Package a completed run from host-authorized stores. */
export async function createWorkflowEvidence({ result, tenantId, receiptStore, artifactStore }) {
  if (typeof tenantId !== "string" || !tenantId.trim()) throw new TypeError("Provide the run's tenant ID.");
  const summary = summarizeWorkflow(result);
  if (!Array.isArray(summary.steps)) throw new TypeError("Evidence requires a finished workflow.");
  const receipts = [];
  for (const { receiptId, receiptStatus, status, verbId } of summary.steps) {
    if (!receiptId) {
      if (status === "ok" || status === "denied") throw new Error("Missing receipt for " + verbId);
      continue;
    }
    const receipt = receiptStore.get(receiptId);
    if (!receipt || receipt.executionId !== receiptId || receipt.verbId !== verbId ||
        receipt.status !== receiptStatus || receipt.tenantId !== tenantId) {
      throw new Error("Missing or mismatched receipt: " + receiptId);
    }
    receipts.push(receipt);
  }
  const csv = exportReceiptsCsv(receipts);
  const reportRef = await artifactStore.put(Buffer.from(JSON.stringify(summary, null, 2) + "\n"), {
    mediaType: "application/json",
  });
  const receiptsRef = await artifactStore.put(Buffer.from(csv), { mediaType: "text/csv" });
  return createArtifactManifest([
    { name: "workflow-summary", reference: reportRef },
    { name: "workflow-receipts", reference: receiptsRef },
  ]);
}
