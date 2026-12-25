import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ArtifactStore } from "@openverb/artifacts";
import { createDashboardRuntime } from "@openverb/dashboards";
import { createArtifactManifest, readManifestArtifact } from "@openverb/artifact-manifest";

const root = await mkdtemp(join(tmpdir(), "openverb-artifact-manifest-"));
try {
  const store = new ArtifactStore(root);
  const runtime = createDashboardRuntime({
    views: [{
      id: "sales", title: "Sales", rows: [{ product: "Mug", total: 70 }],
      charts: [{ id: "total", title: "Total", groupBy: "product", aggregate: "sum", valueField: "total" }],
    }],
    policy: async () => ({ decision: "allow", reasons: [] }),
  });
  const execute = verbId => runtime.execute({
    verbId, args: { view_id: "sales", chart_id: "total" },
    actor: { id: "reviewer", type: "user" }, context: {},
  });
  const csv = await execute("view.export");
  const chart = await execute("chart.inspect");
  assert.equal(csv.ok, true, JSON.stringify(csv.error));
  assert.equal(chart.ok, true, JSON.stringify(chart.error));
  const manifest = createArtifactManifest([
    { name: "sales-csv", reference: await store.put(Buffer.from(csv.result.csv),
      { mediaType: "text/csv", receipt: csv.receipt }) },
    { name: "sales-chart", reference: await store.put(Buffer.from(JSON.stringify(chart.result)),
      { mediaType: "application/json", receipt: chart.receipt }) },
  ]);
  const received = JSON.parse(JSON.stringify(manifest));
  const reader = new ArtifactStore(root);
  const csvBytes = await readManifestArtifact(reader, received, "sales-csv", { mediaType: "text/csv" });
  const chartBytes = await readManifestArtifact(reader, received, "sales-chart", { mediaType: "application/json" });
  assert.match(csvBytes.toString(), /Mug.*,70/);
  assert.deepEqual(JSON.parse(chartBytes).rows, [["Mug", 70]]);
  assert.deepEqual(received.entries.map(item => item.reference.origin.verbId), ["view.export", "chart.inspect"]);
  console.log("One JSON manifest handed off the dashboard CSV and chart, with both producing receipts.");
} finally {
  await rm(root, { recursive: true, force: true });
}
