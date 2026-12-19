import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createRuntime } from "@openverb/runtime";
import { createOpenVerbMcpServer } from "@openverb/mcp";
import { convertOpenApiOperations } from "@openverb/openapi";

const item = { type: "object", properties: { id: { type: "string" }, title: { type: "string" } },
  required: ["id", "title"], additionalProperties: false };
const document = {
  openapi: "3.1.0",
  info: { title: "Example API", version: "1.0.0" },
  paths: {
    "/items/{id}": {
      parameters: [{ name: "id", in: "path", required: true, schema: { type: "string", minLength: 1 } }],
      get: {
        operationId: "getItem",
        parameters: [{ name: "id", in: "path", required: true, schema: { type: "string", minLength: 2 } },
          { name: "verbose", in: "query", schema: { type: "boolean" } }],
        responses: { "200": { $ref: "#/components/responses/Item" } },
      },
      patch: {
        requestBody: { required: true, content: { "application/json": { schema: {
          type: "object", properties: { title: { type: "string", minLength: 1 } },
          required: ["title"], additionalProperties: false,
        } } } },
        responses: { "200": { $ref: "#/components/responses/Item" } },
      },
    },
  },
  components: {
    schemas: { Item: item },
    responses: { Item: { description: "Item", content: { "application/json": { schema: { $ref: "#/components/schemas/Item" } } } } },
  },
};
const read = { path: "/items/{id}", method: "get", responseStatus: "200", id: "item.read",
  version: "0.1.0", visibility: "public", effects: [], handler: "items/read" };
const write = { ...read, method: "patch", id: "item.update", effects: ["item.write"], handler: "items/update" };

const converted = convertOpenApiOperations(document, [read, write]);
assert.deepEqual(converted.map(({ operation }) => operation.method), ["get", "patch"]);
assert.deepEqual(converted[0].verb.inputSchema.required, ["path"]);
assert.deepEqual(converted[1].verb.inputSchema.required, ["path", "body"]);
assert.deepEqual(converted[0].verb.outputSchema, item);
assert.throws(() => convertOpenApiOperations(document, [{ ...read, effects: undefined }]), /effects/);
assert.throws(() => convertOpenApiOperations(document, [read, read]), /duplicate/);
assert.throws(() => convertOpenApiOperations(document, [{ ...read, responseStatus: "201" }]), /status/);
const unsupported = structuredClone(document);
unsupported.components.schemas.Item.properties.title = { type: "string", format: "email" };
assert.throws(() => convertOpenApiOperations(unsupported, [read]), /Unsupported schema keyword/);
unsupported.components.schemas.Item.properties.title = { $ref: "https://example.test/schema" };
assert.throws(() => convertOpenApiOperations(unsupported, [read]), /local JSON Pointer/);
unsupported.components.schemas.Item.properties.title = { $ref: "#/components/schemas/Item" };
assert.throws(() => convertOpenApiOperations(unsupported, [read]), /Circular/);

const legacy = structuredClone(document);
legacy.openapi = "3.0.3";
legacy.components.schemas.Item.properties.title = { type: "string", nullable: true };
assert.deepEqual(convertOpenApiOperations(legacy, [read])[0].verb.outputSchema.properties.title.type, ["string", "null"]);

const verbs = converted.map(({ verb }) => verb);
const runtime = {
  execute: (request) => createRuntime({
    verbs, policy: async (verb) => verb.effects.length
      ? { decision: "deny", reasons: [], code: "REVIEW_REQUIRED", message: "Review required." }
      : { decision: "allow", reasons: [] },
    handlers: { "items/read": async (_, args) => ({ id: args.path.id, title: "Example item" }) },
  }).execute(request),
};
const server = createOpenVerbMcpServer({
  runtime, verbs, actor: { id: "reader", type: "user" }, allowedVerbIds: verbs.map(({ id }) => id),
});
const client = new Client({ name: "openapi-demo", version: "0.1.0" });
const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
try {
  await server.connect(serverTransport);
  await client.connect(clientTransport);
  assert.deepEqual((await client.listTools()).tools.map(({ name }) => name), ["item.read", "item.update"]);
  const invalid = await client.callTool({ name: "item.read", arguments: { path: { id: "x" } } });
  assert.equal(invalid.isError, true);
  const allowed = await client.callTool({ name: "item.read", arguments: { path: { id: "42" } } });
  assert.deepEqual(allowed.structuredContent.result, { id: "42", title: "Example item" });
  assert.ok(allowed.structuredContent.receiptId);
  const denied = await client.callTool({ name: "item.update", arguments: { path: { id: "42" }, body: { title: "New" } } });
  assert.equal(denied.structuredContent.status, "denied");
  assert.ok(denied.structuredContent.receiptId);
} finally {
  await client.close();
  await server.close();
}
console.log("Verified OpenAPI conversion, local references, input validation, and MCP policy and receipt integration.");
