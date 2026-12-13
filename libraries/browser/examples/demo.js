import assert from "node:assert/strict";
import { createServer } from "node:http";
import { chromium } from "playwright";
import { createBrowserRuntime, loadBrowserVerbs } from "@openverb/browser";

const server = createServer((request, response) => {
  if (request.url !== "/review") {
    response.writeHead(404).end();
    return;
  }
  response.setHeader("Content-Type", "text/html; charset=utf-8");
  response.end(`<!doctype html>
    <html lang="en"><title>Project review</title><body>
    <form action="/submitted" method="post">
      <label>Project <input name="project"></label>
      <label>Notes <textarea name="notes"></textarea></label>
      <label>Passphrase <input name="passphrase" type="password"></label>
      <button>Submit</button>
    </form></body></html>`);
});
await new Promise((resolve, reject) => {
  server.once("error", reject);
  server.listen(0, "127.0.0.1", resolve);
});

let browser;
try {
  const origin = `http://127.0.0.1:${server.address().port}`;
  const channel = process.env.OPENVERB_BROWSER_CHANNEL;
  browser = await chromium.launch(channel ? { channel } : {});
  const page = await browser.newPage();
  let submitted = false;
  page.on("request", (request) => { if (request.method() === "POST") submitted = true; });
  const receipts = [];
  const runtime = createBrowserRuntime({
    page, origin, onReceipt: (receipt) => receipts.push(receipt),
    policy: async (_verb, actor) => actor.id === "reviewer"
      ? { decision: "allow", reasons: ["fixture reviewer"] }
      : { decision: "deny", code: "TEST_DENIED", message: "Reviewer required.", reasons: [] },
  });
  const execute = (verbId, args, id = "reviewer") => runtime.execute({
    verbId, args, actor: { type: "user", id }, context: { tenantId: "fixture" },
  });
  const covered = new Set();
  async function check(verb, args, expected) {
    const response = await execute(verb, args);
    assert.equal(response.ok, true, response.error);
    assert.deepEqual(response.result, expected);
    assert.equal(response.receipt.status, "ok");
    assert.equal(response.receipt.verbId, verb);
    assert.equal(response.receipt.actorId, "reviewer");
    assert.equal(response.receipt.tenantId, "fixture");
    assert.ok(response.receipt.executionId);
    covered.add(verb);
  }

  await check("tab.navigate", { path: "/review" }, { url: `${origin}/review`, title: "Project review" });
  await check("page.find_control", { label: "Project" }, {
    label: "Project", kind: "text", visible: true, editable: true,
  });
  const denied = await execute("form.fill", { label: "Project", value: "Denied" }, "guest");
  assert.equal(denied.denied, true);
  assert.equal(denied.receipt.status, "denied");
  assert.equal(await page.getByLabel("Project", { exact: true }).inputValue(), "");
  await check("form.fill", { label: "Project", value: "Bridge review" }, { label: "Project", value: "Bridge review" });
  assert.equal(await page.getByLabel("Project", { exact: true }).inputValue(), "Bridge review");
  for (const [verb, args] of [
    ["tab.navigate", { path: "//example.com/" }],
    ["form.fill", { label: "Passphrase", value: "fixture" }],
    ["form.fill", { label: "Project" }],
    ["form.submit", {}],
  ]) {
    const failed = await execute(verb, args);
    assert.equal(failed.ok, false);
    assert.equal(failed.receipt.status, "error");
  }
  assert.equal(page.url(), `${origin}/review`);
  assert.equal(await page.getByLabel("Passphrase", { exact: true }).inputValue(), "");
  assert.equal(submitted, false);
  assert.deepEqual(covered, new Set(loadBrowserVerbs().map(({ id }) => id)));
  assert.deepEqual(runtime.introspect(), loadBrowserVerbs());
  assert.ok(receipts.some(({ verbId, status }) => verbId === "form.fill" && status === "ok"));
  assert.equal(new Set(receipts.map(({ executionId }) => executionId)).size, receipts.length);
  console.log("Verified packed browser verbs, real form edits, policy denial, and OpenVerb receipts.");
} finally {
  await browser?.close();
  await new Promise((resolve) => server.close(resolve));
}
