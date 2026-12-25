import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { ArtifactStore } from "@openverb/artifacts";
import { createArtifactManifest } from "@openverb/artifact-manifest";
import { summarizeWorkflow } from "@openverb/workflow-report";
import { createWorkflowRuntime, runWorkflow } from "@openverb/workflows";

const root = await mkdtemp(join(tmpdir(), "openverb-workflow-gate-"));
try {
  const store = new ArtifactStore(join(root, "artifacts"));
  const schema = { type: "object", additionalProperties: false };
  const verb = {
    id: "order.review", version: "0.1.0", summary: "Review order", inputSchema: schema,
    outputSchema: schema, effects: [], visibility: "public", handler: "review",
  };
  async function capture(name, total, allowed) {
    const runtime = createWorkflowRuntime({
      verbs: [verb], handlers: { review: async () => ({}) },
      policy: async () => allowed
        ? { decision: "allow", reasons: [] }
        : { decision: "deny", code: "FIXTURE_DENIED", message: "Fixture denied.", reasons: [] },
    });
    const result = await runWorkflow({
      runtime, actor: { type: "user", id: "reviewer" }, context: {},
      document: { version: "1.0", actions: [{ verb: verb.id }] },
    });
    const reference = await store.put(Buffer.from("total\r\n" + total + "\r\n"), { mediaType: "text/csv" });
    const path = join(root, name + ".json");
    await writeFile(path, JSON.stringify({
      workflow: summarizeWorkflow(result),
      artifacts: createArtifactManifest([{ name: "sales-total", reference }]),
    }));
    return path;
  }

  const baseline = await capture("baseline", 70, true);
  const candidate = await capture("candidate", 95, true);
  const denied = await capture("denied", 95, false);
  const cli = fileURLToPath(new URL("../src/cli.js", import.meta.url));
  const check = (path, ...allowed) => spawnSync(process.execPath, [cli, baseline, path, ...allowed], { encoding: "utf8" });
  const unexpectedOutput = check(candidate);
  assert.equal(unexpectedOutput.status, 1, unexpectedOutput.stderr);
  assert.equal(JSON.parse(unexpectedOutput.stdout).failures[0].name, "sales-total");
  const expectedOutput = check(candidate, "sales-total");
  assert.equal(expectedOutput.status, 0, expectedOutput.stderr);
  const unexpectedDenial = check(denied, "sales-total");
  assert.equal(unexpectedDenial.status, 1, unexpectedDenial.stderr);
  assert.equal(JSON.parse(unexpectedDenial.stdout).failures[0].after, "denied");
  assert.equal(check(join(root, "missing.json")).status, 2);
  console.log("The CLI allowed the expected CSV update, flagged the unexpected update, and rejected the workflow denial.");
} finally {
  await rm(root, { recursive: true, force: true });
}
