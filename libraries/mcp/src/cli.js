#!/usr/bin/env node
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { createRuntime } from "@openverb/runtime";
import { startOpenVerbStdio } from "./index.js";

const verbs = [{
  id: "openverb.info",
  version: "0.1.0",
  summary: "Read the OpenVerb MCP installation information.",
  inputSchema: { type: "object", properties: {}, additionalProperties: false },
  outputSchema: {
    type: "object", properties: { name: { type: "string" }, docs: { type: "string" } },
    required: ["name", "docs"], additionalProperties: false,
  },
  effects: [],
  visibility: "public",
  handler: "openverb/info",
}];

function demoOptions() {
  return {
    verbs, allowedVerbIds: ["openverb.info"], actor: { id: "local-mcp-demo", type: "service" },
    runtime: {
      execute: (request) => createRuntime({
        verbs,
        policy: async () => ({ decision: "allow", reasons: [] }),
        handlers: { "openverb/info": async () => ({ name: "OpenVerb MCP", docs: "https://www.openverb.org" }) },
      }).execute(request),
    },
  };
}

async function main() {
  const args = process.argv.slice(2);
  if (args.length === 1 && args[0] === "--help") {
    process.stdout.write("Usage: openverb-mcp [--config <trusted-host-module.mjs>]\n");
    return;
  }
  if (args.length === 0) return startOpenVerbStdio(demoOptions());
  if (args.length !== 2 || args[0] !== "--config") {
    throw new Error("Usage: openverb-mcp [--config <trusted-host-module.mjs>]");
  }
  const configuration = await import(pathToFileURL(resolve(args[1])).href);
  await startOpenVerbStdio(configuration.default);
}

main().catch((error) => {
  process.stderr.write(`OpenVerb MCP could not start: ${error.message}\n`);
  process.exitCode = 1;
});
