import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";

const root = new URL("../", import.meta.url);
const [pkg, listing] = await Promise.all(["package.json", "server.json"].map(async (name) =>
  JSON.parse(await readFile(new URL(name, root), "utf8"))));
assert.equal(listing.name, pkg.mcpName);
assert.equal(listing.version, pkg.version);
assert.deepEqual(listing.packages, [{
  registryType: "npm", identifier: pkg.name, version: pkg.version, transport: { type: "stdio" },
}]);

async function withClient(args, run) {
  const client = new Client({ name: "openverb-verification", version: "0.1.0" });
  const transport = new StdioClientTransport({
    command: process.execPath, args: [fileURLToPath(new URL("src/cli.js", root)), ...args],
  });
  try {
    await client.connect(transport);
    await run(client);
  } finally {
    await client.close();
  }
}

await withClient([], async (client) => {
  assert.deepEqual((await client.listTools()).tools.map(({ name }) => name), ["openverb.info"]);
  const info = await client.callTool({ name: "openverb.info" });
  assert.equal(info.structuredContent.result.name, "OpenVerb MCP");
  assert.ok(info.structuredContent.receiptId);
});

await withClient(["--config", fileURLToPath(new URL("host.mjs", import.meta.url))], async (client) => {
  assert.deepEqual((await client.listTools()).tools.map(({ name }) => name), ["note.read", "note.update"]);
  assert.equal((await client.callTool({ name: "note.internal" })).isError, true);
  const read = await client.callTool({ name: "note.read" });
  assert.equal(read.structuredContent.result.text, "Draft");
  const denied = await client.callTool({ name: "note.update", arguments: { text: "Different revision" } });
  assert.equal(denied.isError, true);
  assert.equal(denied.structuredContent.status, "denied");
  const invalid = await client.callTool({ name: "note.update", arguments: { text: 1 } });
  assert.equal(invalid.isError, true);
  const request = { name: "note.update", arguments: { text: "Approved revision" } };
  const approved = await client.callTool(request);
  assert.equal(approved.structuredContent.status, "ok");
  assert.equal((await client.callTool(request)).structuredContent.status, "denied");
  assert.equal((await client.callTool({ name: "note.read" })).structuredContent.result.text, "Approved revision");
  const ids = [read, denied, approved].map((response) => response.structuredContent.receiptId);
  assert.ok(ids.every((id) => typeof id === "string" && id.length > 0));
  assert.equal(new Set(ids).size, ids.length);
});
console.log("Verified stdio discovery, allowlist, validation, denied writes, exact review, and OpenVerb receipts.");
