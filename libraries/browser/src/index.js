import { readFileSync } from "node:fs";
import { createRuntime } from "@openverb/runtime";

const manifest = new URL("../verbs.json", import.meta.url);
const timeout = 5_000;

export function loadBrowserVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

/**
 * Bind OpenVerb handlers to a host-owned Playwright Page and one trusted origin.
 * The host supplies the OpenVerb policy and the execution actor.
 */
export function createBrowserRuntime({ page, origin, policy, onReceipt, onEvent }) {
  const base = new URL(origin);
  if (!["http:", "https:"].includes(base.protocol) ||
      base.username || base.password || base.href !== `${base.origin}/`) {
    throw new TypeError("Expected a plain HTTP or HTTPS origin.");
  }
  if (typeof policy !== "function") {
    throw new TypeError("Expected a host OpenVerb policy function.");
  }

  function checkPage() {
    if (new URL(page.url()).origin !== base.origin) {
      throw new Error("The page is outside the selected origin.");
    }
  }

  async function withControl(label, operation) {
    checkPage();
    const control = await page.getByLabel(label, { exact: true }).elementHandle({ timeout });
    try {
      const kind = await control.evaluate((element, expectedOrigin) => {
        if (element.ownerDocument.location.origin !== expectedOrigin) return "";
        if (element instanceof HTMLTextAreaElement) return "textarea";
        if (element instanceof HTMLInputElement &&
            ["text", "email", "search", "tel", "url"].includes(element.type)) {
          return element.type;
        }
        return "";
      }, base.origin);
      if (!kind) throw new Error("The label must identify a supported text control on the selected page.");
      return await operation(control, kind);
    } finally {
      await control.dispose();
    }
  }

  const config = {
    verbs: loadBrowserVerbs(),
    policy,
    onReceipt,
    onEvent,
    handlers: {
      "browser/tab.navigate": async (_context, { path }) => {
        const target = new URL(path, base);
        if (target.origin !== base.origin || !path.startsWith("/") ||
            target.username || target.password) {
          throw new Error("Navigation must use a path on the selected origin.");
        }
        const response = await page.goto(target.href, { waitUntil: "domcontentloaded", timeout });
        checkPage();
        if (response && !response.ok()) throw new Error(`The page returned HTTP ${response.status()}.`);
        return { url: page.url(), title: await page.title() };
      },
      "browser/page.find_control": async (_context, { label }) => withControl(label, async (control, kind) => ({
        label, kind, visible: await control.isVisible(), editable: await control.isEditable(),
      })),
      "browser/form.fill": async (_context, { label, value }) => withControl(label, async (control) => {
        await control.fill(value, { timeout });
        return { label, value: await control.inputValue({ timeout }) };
      }),
    },
  };
  return {
    introspect: loadBrowserVerbs,
    // This runtime release accumulates events and reuses an execution ID within an instance.
    execute: (request) => createRuntime(config).execute(request),
  };
}
