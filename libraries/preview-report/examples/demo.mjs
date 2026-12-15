import assert from "node:assert/strict";
import { createPreviewReportRuntime } from "@openverb/preview-report";

const png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNQCDgAAAHEATHdwxSRAAAAAElFTkSuQmCC";
const evidence = {
  title: "Settings & notifications",
  route: "/settings",
  steps: ["Open Settings", "Select <script>alert(1)</script>"],
  consoleErrors: ["<img src=https://example.test/track onerror=alert(1)>"],
  screenshots: [{ label: 'Before "save"', pngBase64: png }],
};
const policy = async (_, actor) => actor.id === "editor"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", code: "REPORT_DENIED", message: "Report access denied.", reasons: [] };
const runtime = createPreviewReportRuntime({ evidence, policy });
evidence.steps[0] = "Changes after creating the runtime";
const execute = (verbId, id = "editor") => runtime.execute({
  verbId, args: {}, actor: { id, type: "user" }, context: { tenantId: "fixture" },
});
const html = await execute("report.export_html");
const draft = await execute("report.draft_issue");
assert.equal(html.ok, true);
assert.equal(draft.ok, true);
assert.deepEqual(runtime.introspect().map(({ id }) => id).sort(), [draft.receipt.verbId, html.receipt.verbId].sort());
assert.equal(html.receipt.status, "ok");
assert.equal(draft.receipt.status, "ok");
assert.notEqual(html.receipt.executionId, draft.receipt.executionId);
assert.equal(html.result.format, "html");
assert.match(html.result.html, /default-src 'none'/);
assert.match(html.result.html, /Settings &amp; notifications/);
assert.match(html.result.html, /Select &lt;script&gt;/);
assert.match(html.result.html, /&lt;img src=https:/);
assert.ok(html.result.html.includes(`src="data:image/png;base64,${png}"`));
assert.ok(!html.result.html.includes("Changes after"));
assert.ok(!html.result.html.includes("<script>"));
assert.equal(draft.result.title, evidence.title);
assert.match(draft.result.body, /1\. Open Settings/);
assert.match(draft.result.body, /Before "save"/);
assert.ok(!draft.result.body.includes(png));
assert.equal((await execute("report.export_html", "viewer")).denied, true);
assert.throws(() => createPreviewReportRuntime({ evidence: { ...evidence, route: "/settings?secret=1" }, policy }), /route/);
assert.throws(() => createPreviewReportRuntime({
  evidence: { ...evidence, screenshots: [{ label: "Bad", pngBase64: "PHN2Zy8+" }] }, policy,
}), /PNG/);
console.log("Verified report HTML escaping, embedded PNG evidence, issue drafts, and OpenVerb receipts.");
