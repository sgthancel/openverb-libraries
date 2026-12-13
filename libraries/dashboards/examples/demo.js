import assert from "node:assert/strict";
import { createDashboardRuntime, loadDashboardVerbs } from "@openverb/dashboards";

const views = [{
  id: "review",
  title: "Monthly review",
  filterFields: ["region", "month"],
  rows: [
    { region: "North", month: "November", product: "Bridge", revenue: 120 },
    { region: "North", month: "November", product: "Bridge", revenue: 30 },
    { region: "South", month: "November", product: "Rail", revenue: 500 },
    { region: "North", month: "October", product: "Rail", revenue: 90 },
    { region: "North", month: "November", product: "=2+2", revenue: -8 },
    { region: "North", month: "November", product: 'Road, "A"', revenue: 5 },
  ],
  charts: [
    { id: "revenue", title: "Revenue by product", groupBy: "product", aggregate: "sum", valueField: "revenue" },
    { id: "orders", title: "Orders by product", groupBy: "product", aggregate: "count" },
  ],
}];
const receipts = [];
const policy = async (verb, actor) => verb.id !== "filter.set" || actor.id === "reviewer"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", code: "FILTER_DENIED", message: "Reviewer required.", reasons: [] };
const runtime = createDashboardRuntime({ views, policy, onReceipt: (receipt) => receipts.push(receipt) });
const request = (verbId, args, id = "reviewer") => ({
  verbId, args, actor: { id, type: "user" }, context: { tenantId: "fixture" },
});
const covered = new Set();

async function check(verb, args, expected) {
  const result = await runtime.execute(request(verb, args));
  assert.equal(result.ok, true, result.error);
  assert.equal(result.receipt.status, "ok");
  assert.equal(result.receipt.verbId, verb);
  assert.deepEqual(result.result, expected);
  covered.add(verb);
}

await check("dashboard.list_views", {}, { views: [{
  view_id: "review", title: "Monthly review", charts: [
    { chart_id: "revenue", title: "Revenue by product" }, { chart_id: "orders", title: "Orders by product" },
  ],
}] });
await check("filter.set", { view_id: "review", field: "region", values: ["North", "North"] }, {
  view_id: "review", filters: [{ field: "region", values: ["North"] }],
});
const denied = await runtime.execute(request(
  "filter.set", { view_id: "review", field: "region", values: ["South"] }, "guest",
));
assert.equal(denied.denied, true);
assert.equal(denied.receipt.status, "denied");
await check("filter.set", { view_id: "review", field: "month", values: ["November"] }, {
  view_id: "review", filters: [{ field: "region", values: ["North"] }, { field: "month", values: ["November"] }],
});

const selection = { view_id: "review", chart_id: "revenue" };
await check("chart.inspect", selection, {
  ...selection, columns: ["product", "revenue"], rows: [["Bridge", 150], ["=2+2", -8], ['Road, "A"', 5]],
  matched_rows: 4,
});
await check("view.export", selection, {
  content_type: "text/csv", row_count: 3,
  csv: "\"product\",\"revenue\"\r\n\"Bridge\",150\r\n\"'=2+2\",-8\r\n\"Road, \"\"A\"\"\",5\r\n",
});
await check("filter.set", { view_id: "review", field: "month", values: [] }, {
  view_id: "review", filters: [{ field: "region", values: ["North"] }],
});
const orders = { view_id: "review", chart_id: "orders" };
await check("chart.inspect", orders, {
  ...orders, columns: ["product", "count"], rows: [["Bridge", 2], ["Rail", 1], ["=2+2", 1], ['Road, "A"', 1]],
  matched_rows: 5,
});

for (const [verb, args] of [
  ["filter.set", { view_id: "review", field: "revenue", values: [0] }],
  ["chart.inspect", { view_id: "review", chart_id: "missing" }],
  ["view.export", { ...selection, filename: "ignored.csv" }],
]) {
  const failure = await runtime.execute(request(verb, args));
  assert.equal(failure.ok, false);
  assert.equal(failure.receipt.status, "error");
}
const otherViewer = createDashboardRuntime({ views, policy });
const unfiltered = await otherViewer.execute(request("chart.inspect", selection));
assert.equal(unfiltered.result.matched_rows, 6);
assert.deepEqual(covered, new Set(loadDashboardVerbs().map(({ id }) => id)));
assert.deepEqual(runtime.introspect(), loadDashboardVerbs());
assert.equal(new Set(receipts.map(({ executionId }) => executionId)).size, receipts.length);
console.log("Verified dashboard filters, chart and CSV parity, isolated sessions, and OpenVerb receipts.");
