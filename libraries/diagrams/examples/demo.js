import assert from "node:assert/strict";
import { instance } from "@viz-js/viz";
import { createDiagramRuntime, loadDiagramVerbs } from "@openverb/diagrams";

const label = 'Review "packet" <draft> \\N';
const nodes = [{ id: "start", label: "Start" }];
const edges = [{ from: "start", to: "review", label: "Open" }];
const receipts = [];
const policy = async (verb, actor) => !verb.effects.length || actor.id === "editor"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", code: "EDIT_DENIED", message: "Editor required.", reasons: [] };
const runtime = createDiagramRuntime({ nodes, edges, policy, onReceipt: (receipt) => receipts.push(receipt) });
const execute = (verbId, args = {}, id = "editor") => runtime.execute({
  verbId, args, actor: { id, type: "user" }, context: { tenantId: "fixture" },
});
const covered = new Set();

async function result(verb, args) {
  const response = await execute(verb, args);
  assert.equal(response.ok, true, response.error);
  assert.equal(response.receipt.verbId, verb);
  assert.equal(response.receipt.status, "ok");
  covered.add(verb);
  return response.result;
}

assert.deepEqual(await result("diagram.inspect"), { nodes, edges });
assert.deepEqual(await result("diagram.validate"), { valid: false, issues: [
  { severity: "error", code: "missing_endpoint", message: "Missing node on edge start -> review." },
] });
assert.equal((await execute("diagram.export")).ok, false);
const denied = await execute("node.add", { id: "review", label }, "viewer");
assert.equal(denied.denied, true);
assert.equal(denied.receipt.status, "denied");
assert.deepEqual(await result("node.add", { id: "review", label }), { node: { id: "review", label } });
assert.deepEqual(await result("node.add", { id: "end", label: "File review" }), {
  node: { id: "end", label: "File review" },
});
assert.deepEqual((await result("diagram.validate")).issues.map(({ code }) => code), ["disconnected"]);
assert.deepEqual(await result("edge.connect", { from: "review", to: "end", label: "Approved" }), {
  edge: { from: "review", to: "end", label: "Approved" },
});
assert.deepEqual(await result("diagram.validate"), { valid: true, issues: [] });
assert.equal((await execute("edge.connect", { from: "end", to: "missing" })).ok, false);
assert.equal((await execute("edge.connect", { from: "review", to: "end" })).ok, false);
assert.equal((await execute("node.add", { id: "a", label: "line\nbreak" })).ok, false);
assert.equal((await execute("node.delete", { id: "end" })).ok, false);

const output = await result("diagram.export");
assert.equal(output.format, "dot");
const graphviz = await instance();
const graph = graphviz.renderJSON(output.dot);
assert.deepEqual(graph.objects.map(({ name }) => name), ["n0", "n1", "n2"]);
assert.deepEqual(graph.edges.map(({ tail, head }) => [tail, head]), [[0, 1], [1, 2]]);
const svg = graphviz.renderString(output.dot, { format: "svg" });
assert.match(svg, /Review.*packet.*&lt;draft&gt;.*\\N/);
assert.match(svg, />Approved</);
assert.deepEqual(await result("edge.connect", { from: "end", to: "review" }), {
  edge: { from: "end", to: "review", label: "" },
});
assert.deepEqual(await result("diagram.validate"), { valid: true, issues: [
  { severity: "warning", code: "cycle", message: "The diagram contains a directed cycle." },
] });
assert.equal(nodes.length, 1);
assert.equal(edges.length, 1);
assert.deepEqual(covered, new Set(loadDiagramVerbs().map(({ id }) => id)));
assert.equal(new Set(receipts.map(({ executionId }) => executionId)).size, receipts.length);
console.log("Verified diagram repair, cycle warnings, Graphviz output, and OpenVerb receipts.");
