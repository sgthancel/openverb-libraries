import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";

const validName = /^[a-zA-Z0-9_.-]{1,128}$/;

function reply(payload, isError = false) {
  return {
    content: [{ type: "text", text: JSON.stringify(payload) }],
    structuredContent: payload,
    ...(isError ? { isError: true } : {}),
  };
}

export function createOpenVerbMcpServer({ runtime, verbs, allowedVerbIds, actor, context = {} }) {
  if (typeof runtime?.execute !== "function" || !Array.isArray(verbs)
      || !Array.isArray(allowedVerbIds) || !actor?.id || !actor?.type) {
    throw new TypeError("Supply a runtime, verb definitions, a tool allowlist, and a host actor.");
  }

  const hostActor = structuredClone(actor);
  const hostContext = structuredClone(context);
  const tools = new Map();
  for (const id of allowedVerbIds) {
    const matches = verbs.filter((verb) => verb.id === id);
    const [verb] = matches;
    if (typeof id !== "string" || !validName.test(id) || tools.has(id)
        || matches.length !== 1 || verb.visibility !== "public" || verb.inputSchema?.type !== "object") {
      throw new Error("Only unique public verbs with object input schemas can be exposed: " + id);
    }
    tools.set(id, {
      name: id,
      description: verb.description ?? verb.summary,
      inputSchema: structuredClone(verb.inputSchema),
    });
  }

  const server = new Server({ name: "openverb", version: "0.1.0" }, { capabilities: { tools: {} } });
  server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: [...tools.values()] }));
  server.setRequestHandler(CallToolRequestSchema, async ({ params }) => {
    if (!tools.has(params.name)) return reply({ status: "error", message: "Unknown tool." }, true);

    try {
      const result = await runtime.execute({
        verbId: params.name,
        args: params.arguments ?? {},
        actor: structuredClone(hostActor),
        context: structuredClone(hostContext),
      });
      const receiptId = result.receipt?.executionId ?? null;
      if (result.ok) return reply({ status: "ok", result: result.result ?? null, receiptId });
      if (result.denied) return reply({ status: "denied", receiptId }, true);
      return reply({ status: "error", receiptId }, true);
    } catch {
      return reply({ status: "error", message: "OpenVerb execution failed." }, true);
    }
  });
  return server;
}

export async function startOpenVerbStdio(options) {
  const server = createOpenVerbMcpServer(options);
  await server.connect(new StdioServerTransport());
  return server;
}
