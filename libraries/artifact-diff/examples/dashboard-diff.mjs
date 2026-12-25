import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ArtifactStore } from "@openverb/artifacts";
import { createArtifactManifest, readManifestArtifact } from "@openverb/artifact-manifest";
import { createDashboardRuntime } from "@openverb/dashboards";
import { compareArtifactManifests } from "@openverb/artifact-diff";

const root = await mkdtemp(join(tmpdir(), "openverb-artifact-diff-"));
const store = new ArtifactStore(root);
try {
  async function capture(revenue) {
    const runtime = createDashboardRuntime({
      views: [{
        id: "sales", title: "Sales", rows: [{ product: "Mug", revenue }],
        charts: [
          { id: "revenue", title: "Revenue", groupBy: "product", aggregate: "sum", valueField: "revenue" },
          { id: "count", title: "Count", groupBy: "product", aggregate: "count" },
        ],
      }],
      policy: async () => ({ decision: "allow", reasons: [] }),
    });
    const entries = [];
    for (const chartId of ["revenue", "count"]) {
      const result = await runtime.execute({
        verbId: "view.export", args: { view_id: "sales", chart_id: chartId },
        actor: { id: "reviewer", type: "user" }, context: {},
      });
      assert.equal(result.ok, true, JSON.stringify(result.error));
      entries.push({ name: chartId, reference: await store.put(Buffer.from(result.result.csv),
        { mediaType: result.result.content_type, receipt: result.receipt }) });
    }
    return JSON.parse(JSON.stringify(createArtifactManifest(entries)));
  }

  const baseline = await capture(70);
  const candidate = await capture(95);
  assert.notEqual(baseline.entries[1].reference.id, candidate.entries[1].reference.id);
  const { changes } = compareArtifactManifests(baseline, candidate);
  assert.deepEqual(changes.map(({ name, status, contentChanged }) => [name, status, contentChanged]),
                   [["revenue", "changed", true]]);
  const csv = await readManifestArtifact(new ArtifactStore(root), candidate, "revenue", { mediaType: "text/csv" });
  assert.match(csv.toString(), /Mug.*,95/);
  console.log("Compared two dashboard handoffs: revenue CSV changed, count CSV stayed identical.");
} finally {
  await rm(root, { recursive: true, force: true });
}
