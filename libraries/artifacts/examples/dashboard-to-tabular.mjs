import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { createDashboardRuntime } from "@openverb/dashboards";
import { ArtifactStore } from "@openverb/artifacts";

const root = await mkdtemp(join(tmpdir(), "openverb-artifacts-demo-"));
try {
  const runtime = createDashboardRuntime({
    views: [{
      id: "sales", title: "Sales",
      rows: [{ product: "Mug", revenue: 7000 }, { product: "Bowl", revenue: 1500 }],
      charts: [{ id: "revenue", title: "Revenue", groupBy: "product", aggregate: "sum", valueField: "revenue" }],
    }],
    policy: async () => ({ decision: "allow", reasons: [] }),
  });
  const result = await runtime.execute({
    verbId: "view.export", args: { view_id: "sales", chart_id: "revenue" },
    actor: { id: "reference-demo", type: "user" }, context: {},
  });
  assert.equal(result.ok, true, JSON.stringify(result.error));
  const directory = join(root, "artifacts");
  const reference = await new ArtifactStore(directory).put(Buffer.from(result.result.csv), {
    mediaType: result.result.content_type, receipt: result.receipt,
  });
  // Simulate a separate workflow step receiving only serialized metadata.
  const received = JSON.parse(JSON.stringify(reference));
  assert.equal(received.origin.verbId, "view.export");
  assert.equal(received.origin.receiptId, result.receipt.id ?? result.receipt.executionId);
  assert.equal(received.mediaType, "text/csv");
  const csv = await new ArtifactStore(directory).read(received);
  const input = join(root, "dashboard.csv");
  await writeFile(input, csv, { flag: "wx" });
  const check = fileURLToPath(new URL("./validate_csv.py", import.meta.url));
  const { stdout } = await promisify(execFile)(process.env.OPENVERB_PYTHON ?? "python", [check, input]);
  assert.deepEqual(JSON.parse(stdout), { accepted: 2, rejected: 0, total: 8500 });
  console.log("Dashboard CSV -> artifact reference -> Tabular: 2 accepted rows, 0 rejected, total 8500.");
} finally {
  await rm(root, { recursive: true, force: true });
}
