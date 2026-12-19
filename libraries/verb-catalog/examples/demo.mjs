import assert from "node:assert/strict";
import { loadDiagramVerbs, createDiagramRuntime } from "@openverb/diagrams";
import { createVerbCatalog, createVerbCatalogRuntime, loadVerbCatalogVerbs } from "@openverb/verb-catalog";

const diagramVerbs = loadDiagramVerbs();
const pythonManifest = {
  namespace: "openverb.tabular", version: "0.1.0",
  verbs: [{
    name: "table.profile", category: "tabular", description: "Profile data columns.",
    params: {}, returns: { row_count: { type: "number", description: "Row count" } },
  }],
};
const versions = [
  { ...diagramVerbs[0], visibility: "internal" },
  { ...diagramVerbs[0], version: "0.2.0" },
];
const sources = [
  { id: "@openverb/diagrams", manifest: diagramVerbs },
  { id: "openverb-tabular", manifest: pythonManifest },
  { id: "custom-diagrams", manifest: versions },
];
const catalog = createVerbCatalog({ sources });
assert.equal(catalog.listSources().length, 3);
assert.equal(catalog.search().total, diagramVerbs.length + 3);
assert.deepEqual(catalog.search({ query: "PROFILE columns", format: "python" }).entries.map((entry) => entry.id), ["table.profile"]);
assert.equal(catalog.search({ visibility: "unspecified" }).total, 1);
assert.equal(catalog.search({ visibility: "internal" }).total, 1);
assert.equal(catalog.search({ category: "tabular" }).total, 1);
assert.equal(catalog.search({ effect: "diagram.edit" }).total, diagramVerbs.filter((verb) => verb.effects.includes("diagram.edit")).length);
assert.equal(catalog.search({ source: "custom-diagrams", limit: 1, offset: 1 }).entries[0].version, "0.2.0");
assert.equal(catalog.search({ offset: 100 }).entries.length, 0);
const key = { source: "@openverb/diagrams", id: diagramVerbs[0].id, version: diagramVerbs[0].version };
const entry = catalog.describe(key);
assert.deepEqual(entry.definition, diagramVerbs[0]);
assert.equal(catalog.describe({ ...key, version: "9.0.0" }), null);
entry.definition.summary = "changed";
assert.equal(catalog.describe(key).definition.summary, diagramVerbs[0].summary);
assert.deepEqual(catalog.describe({ source: "openverb-tabular", id: "table.profile", version: "0.1.0" }).definition,
  pythonManifest.verbs[0]);
const sourceSnapshot = structuredClone(sources);
sourceSnapshot[0].manifest[0].summary = "before";
const isolated = createVerbCatalog({ sources: sourceSnapshot });
sourceSnapshot[0].manifest[0].summary = "after";
assert.equal(isolated.describe(key).definition.summary, "before");
assert.throws(() => createVerbCatalog({ sources: [sources[0], sources[0]] }), /Duplicate catalog source/);
assert.throws(() => createVerbCatalog({ sources: [{ id: "bad", manifest: [diagramVerbs[0], diagramVerbs[0]] }] }), /Duplicate verb/);
assert.throws(() => createVerbCatalog({ sources: [{ id: "bad", manifest: [{ id: "bad" }] }] }), /Invalid/);
assert.throws(() => catalog.search({ limit: 101 }), /Invalid/);

const actor = { id: "reader", type: "user" };
const receipts = [];
const policy = async (_verb, actor) => actor.id === "reader"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", reasons: [], code: "DENIED", message: "Catalog access denied." };
const runtime = createVerbCatalogRuntime({ sources, policy, onReceipt: (receipt) => receipts.push(receipt) });
const executed = new Set();
async function execute(verbId, args = {}) {
  const response = await runtime.execute({ verbId, args, actor, context: {} });
  assert.equal(response.ok, true, response.error);
  assert.equal(response.receipt.verbId, verbId);
  assert.equal(response.receipt.status, "ok");
  assert.equal(response.events.filter((event) => event.type === "policy.allowed").length, 1);
  assert.ok(response.events.every((event) => event.executionId === response.receipt.executionId));
  executed.add(verbId);
  return response.result;
}
assert.deepEqual((await execute("catalog.list_sources")).sources, catalog.listSources());
assert.deepEqual(await execute("catalog.search", { query: "diagram", limit: 2 }),
  catalog.search({ query: "diagram", limit: 2 }));
assert.deepEqual((await execute("catalog.describe", key)).entry, catalog.describe(key));
assert.equal((await execute("catalog.describe", { ...key, version: "9.0.0" })).entry, null);
assert.deepEqual([...executed].sort(), loadVerbCatalogVerbs().map((verb) => verb.id).sort());
assert.equal((await runtime.execute({ verbId: "catalog.search", args: { limit: 0 }, actor, context: {} })).ok, false);
assert.equal((await runtime.execute({ verbId: "catalog.search", args: {}, actor: { ...actor, id: "blocked" }, context: {} })).denied, true);
assert.ok(receipts.some((receipt) => receipt.status === "denied"));
assert.equal(new Set(receipts.map((receipt) => receipt.executionId)).size, receipts.length);

const diagramRuntime = createDiagramRuntime({ nodes: [{ id: "start", label: "Start" }], edges: [], policy });
const fromRuntime = createVerbCatalog({ sources: [{ id: "live", manifest: diagramRuntime.introspect() }] });
assert.equal(fromRuntime.search().total, diagramVerbs.length);
assert.equal((await diagramRuntime.execute({ verbId: "diagram.inspect", args: {}, actor, context: {} })).ok, true);
console.log("Verified catalog discovery, exact definitions, cross-format search, versions, pagination, policy, receipts, and runtime introspection.");
