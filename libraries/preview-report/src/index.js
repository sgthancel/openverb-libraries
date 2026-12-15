import { readFileSync } from "node:fs";
import { createRuntime } from "@openverb/runtime";

const manifest = new URL("../verbs.json", import.meta.url);
const PNG_HEADER = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
const MAX_IMAGE_BYTES = 2 * 1024 * 1024;

export function loadPreviewReportVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

function text(value, label, max) {
  if (typeof value !== "string" || !value.trim() || value.length > max ||
      /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/u.test(value)) {
    throw new TypeError(`Expected nonempty ${label} of at most ${max} characters.`);
  }
  return value;
}

function items(values, label, max) {
  if (!Array.isArray(values) || values.length > max) {
    throw new TypeError(`Expected at most ${max} ${label}.`);
  }
  return values;
}

function screenshot({ label, pngBase64 }) {
  text(label, "screenshot label", 160);
  if (typeof pngBase64 !== "string" || pngBase64.length > 4 * Math.ceil(MAX_IMAGE_BYTES / 3)) {
    throw new TypeError("Expected an encoded PNG screenshot of at most 2 MiB.");
  }
  const bytes = Buffer.from(pngBase64, "base64");
  if (bytes.length < 33 || bytes.length > MAX_IMAGE_BYTES ||
      bytes.toString("base64") !== pngBase64 || !bytes.subarray(0, 8).equals(PNG_HEADER) ||
      bytes.readUInt32BE(8) !== 13 || bytes.toString("ascii", 12, 16) !== "IHDR") {
    throw new TypeError("Expected a PNG screenshot with canonical base64 encoding.");
  }
  for (const offset of [16, 20]) {
    const size = bytes.readUInt32BE(offset);
    if (!size || size > 8192) throw new RangeError("Expected screenshot dimensions from 1 to 8192 pixels.");
  }
  return { label, pngBase64 };
}

const escapes = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const escapeHtml = (value) => value.replace(/[&<>"']/g, (character) => escapes[character]);

function renderHtml({ title, route, steps, consoleErrors, screenshots }) {
  return [
    "<!doctype html>", '<html lang="en"><head><meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">',
    `<title>${escapeHtml(title)}</title>`,
    "<style>body{font:1rem system-ui;margin:2rem auto;padding:0 1rem;max-width:50rem}pre,li,figcaption{white-space:pre-wrap;overflow-wrap:anywhere}img{max-width:100%;height:auto}figure{margin:1rem 0}</style>",
    `</head><body><main><h1>${escapeHtml(title)}</h1>`,
    `<p>Route <code>${escapeHtml(route)}</code></p>`,
    "<h2>Reproduction steps</h2><ol>",
    ...steps.map((step) => `<li>${escapeHtml(step)}</li>`),
    "</ol>",
    ...(consoleErrors.length ? ["<h2>Console errors</h2>",
      ...consoleErrors.map((error) => `<pre>${escapeHtml(error)}</pre>`)] : []),
    ...(screenshots.length ? ["<h2>Screenshots</h2>",
      ...screenshots.map(({ label, pngBase64 }) => `<figure><img alt="${escapeHtml(label)}" src="data:image/png;base64,${pngBase64}"><figcaption>${escapeHtml(label)}</figcaption></figure>`)] : []),
    "</main></body></html>",
  ].join("\n");
}

export function createPreviewReportRuntime({ evidence, policy, onReceipt, onEvent }) {
  if (typeof policy !== "function") throw new TypeError("Expected a host OpenVerb policy.");
  const title = text(evidence.title, "title", 160);
  if (/[\r\n\t]/u.test(title)) throw new TypeError("Expected a single-line title.");
  const route = text(evidence.route, "route", 500);
  if (!/^\/(?!\/)[^?#\\\s]*$/u.test(route)) throw new TypeError("Expected a route path without query or fragment.");
  const steps = items(evidence.steps, "reproduction steps", 25).map((step) => text(step, "step", 1500));
  if (!steps.length) throw new TypeError("Provide at least one reproduction step.");
  const consoleErrors = items(evidence.consoleErrors ?? [], "console errors", 25)
    .map((error) => text(error, "console error", 4000));
  const screenshots = items(evidence.screenshots ?? [], "screenshots", 3).map(screenshot);
  const report = { title, route, steps, consoleErrors, screenshots };

  const config = {
    verbs: loadPreviewReportVerbs(), policy, onReceipt, onEvent,
    handlers: {
      "preview-report/report.export_html": async () => ({ format: "html", html: renderHtml(report) }),
      "preview-report/report.draft_issue": async () => ({
        title,
        body: [
          `Route: ${route}`, "", "Reproduction steps",
          ...steps.map((step, index) => `${index + 1}. ${step}`),
          ...(consoleErrors.length ? ["", "Console errors", ...consoleErrors] : []),
          ...(screenshots.length ? ["", "Screenshots in the HTML report", ...screenshots.map(({ label }) => label)] : []),
        ].join("\n"),
      }),
    },
  };
  return { introspect: loadPreviewReportVerbs, execute: (request) => createRuntime(config).execute(request) };
}
