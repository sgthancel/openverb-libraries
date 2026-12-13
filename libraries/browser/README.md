# OpenVerb Browser

`@openverb/browser` binds a host-owned Playwright page to the npm OpenVerb framework runtime. It provides three verbs.

| Verb | What it does |
| --- | --- |
| `tab.navigate` | Opens a root-relative path on the configured origin. |
| `page.find_control` | Inspects a text control by its exact accessible label. |
| `form.fill` | Fills a supported text control and reports the value for review. |

Pass a trusted origin, Playwright page, and policy callback to `createBrowserRuntime`. Use the normal OpenVerb request envelope with `verbId`, `args`, `actor`, and `context`. The runtime returns its own result, receipt, and events.

```js
import { createBrowserRuntime } from "@openverb/browser";

const runtime = createBrowserRuntime({ page, origin: "https://example.com", policy });
const response = await runtime.execute({
  verbId: "tab.navigate",
  args: { path: "/review" },
  actor: { type: "user", id: "reviewer" },
  context: {},
});
```

Use a dedicated browser context for a trusted form. The adapter checks the origin before interacting with controls and after navigation. The host controls browser networking and any submission. Password fields, arbitrary clicks, downloads, and form submission are outside this pilot's coverage. Page scripts can react to input events.

Build a tarball with `npm pack` in this library directory, install it alongside Playwright, and run the packaged example after `npx playwright install chromium`:

```sh
node node_modules/@openverb/browser/examples/demo.js
```
