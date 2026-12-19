import assert from "node:assert/strict";
import { loadDiagramVerbs, createDiagramRuntime } from "@openverb/diagrams";
import { validateManifest, compareManifests } from "@openverb/manifest-validator";

const verbs = loadDiagramVerbs();
assert.deepEqual(validateManifest(verbs), { valid: true, format: "runtime", issues: [] });
assert.equal(validateManifest(verbs[0]).valid, true);
const malformed = structuredClone(verbs);
malformed[0].inputSchema = { type: "does-not-exist" };
malformed[0].visibility = "unknown";
malformed[0].effects = "read";
malformed.push(structuredClone(verbs[0]));
const invalid = validateManifest(malformed);
assert.equal(invalid.valid, false);
assert.deepEqual(invalid.issues.map((issue) => issue.code).sort(),
  ["duplicate_verb", "invalid_effects", "invalid_schema", "invalid_visibility"].sort());
assert.equal(invalid.issues.find((issue) => issue.code === "invalid_schema").path, "/0/inputSchema");
assert.equal(validateManifest([{ ...verbs[0], inputSchema: { $ref: "https://example.test/schema" } }]).valid, false);
assert.equal(validateManifest(null).valid, false);
assert.throws(() => compareManifests(verbs, malformed), /invalid manifest/);

assert.deepEqual(compareManifests(verbs, structuredClone(verbs)), { status: "compatible", changes: [] });
const edited = structuredClone(verbs);
edited[0].inputSchema = { ...edited[0].inputSchema, required: ["added"], properties: { added: { type: "string" } } };
edited[0].effects = ["example.write"];
assert.equal(compareManifests(verbs, edited).status, "review");
assert.deepEqual(compareManifests(verbs, edited).changes.map((change) => change.code), ["schema_changed", "effects_changed"]);
edited[0].visibility = "internal";
assert.equal(compareManifests(verbs, edited).status, "breaking");
const removed = compareManifests(verbs, verbs.slice(1));
assert.deepEqual(removed, { status: "breaking", changes: [{ severity: "breaking", code: "verb_removed", verbId: verbs[0].id, path: "" }] });
assert.equal(compareManifests(verbs.slice(1), verbs).status, "compatible");
assert.equal(validateManifest([verbs[0], { ...verbs[0], version: "0.2.0" }]).valid, false);

const manifest = {
  namespace: "openverb.tabular",
  version: "0.1.0",
  verbs: [{ name: "table.profile", category: "tabular", description: "Profile data.",
    params: { source: { type: "string", required: true }, columns: { type: "array<string>", required: false } },
    returns: { count: { type: "number" }, rows: { type: "array<object>" } } }],
};
assert.deepEqual(validateManifest(manifest), { valid: true, format: "python", issues: [] });
const pythonInvalid = structuredClone(manifest);
pythonInvalid.verbs[0].params.source.required = "true";
pythonInvalid.verbs[0].returns.rows = null;
assert.deepEqual(validateManifest(pythonInvalid).issues.map((issue) => issue.path), [
  "/verbs/0/params/source", "/verbs/0/returns/rows",
]);
const next = structuredClone(manifest);
next.version = "0.2.0";
next.verbs[0].params.delimiter = { type: "string", required: false };
assert.equal(compareManifests(manifest, next).status, "compatible");
next.verbs[0].params.columns.required = true;
next.verbs[0].params.source.type = "number";
delete next.verbs[0].returns.rows;
const changes = compareManifests(manifest, next);
assert.equal(changes.status, "breaking");
assert.deepEqual(changes.changes.map((change) => change.code), [
  "parameter_type_changed", "parameter_now_required", "parameter_added", "return_removed",
]);
assert.equal(compareManifests(manifest, { ...manifest, namespace: "openverb.other" }).status, "breaking");
assert.throws(() => compareManifests(verbs, manifest), /same format/);

const runtime = createDiagramRuntime({
  nodes: [{ id: "start", label: "Start" }], edges: [],
  policy: async () => ({ decision: "allow", reasons: [] }),
});
assert.equal(validateManifest(runtime.introspect()).valid, true);
const response = await runtime.execute({ verbId: "diagram.inspect", args: {}, actor: { id: "demo", type: "user" }, context: {} });
assert.equal(response.ok, true, response.error);
assert.equal(response.receipt.verbId, "diagram.inspect");
console.log("Verified runtime and Python manifests, schema diagnostics, duplicate detection, contract change reports, and actual runtime execution.");
