# OpenVerb Preview Report

Build a shareable report from evidence a host collected and selected. It works with OpenPreview, test runners, and other applications that can supply a route, reproduction steps, console errors, and PNG screenshots.

```js
import { createPreviewReportRuntime } from "@openverb/preview-report";

const runtime = createPreviewReportRuntime({
  evidence: {
    title: "Settings panel does not load",
    route: "/settings",
    steps: ["Open Settings", "Select Notifications"],
    consoleErrors: ["Settings request failed"],
    screenshots: [], // Up to three { label, pngBase64 } objects
  },
  policy: async () => ({ decision: "allow", reasons: [] }),
});

const response = await runtime.execute({
  verbId: "report.export_html", args: {},
  actor: { id: "reviewer", type: "user" }, context: {},
});
```

- `report.export_html` returns a self-contained HTML document with inline PNGs and escaped evidence text.
- `report.draft_issue` returns a title and text body for review. Screenshot labels are included in the draft, and the image bytes stay in the HTML report.

The host selects the evidence and decides where to save or share the result. Review screenshots and log messages before sharing because they can contain private data. The adapter accepts path-only routes and keeps the host's selection in memory. It does not capture a browser session or post an issue.

Run the packaged conformance example with `node node_modules/@openverb/preview-report/examples/demo.mjs`.
