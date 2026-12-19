# OpenVerb OpenAPI

Convert explicitly selected OpenAPI 3.0 and 3.1 operations into action definitions that can be registered with the OpenVerb runtime.

```js
import { convertOpenApiOperations } from "@openverb/openapi";

const [{ verb, operation }] = convertOpenApiOperations(document, [{
  path: "/items/{id}", method: "get", responseStatus: "200",
  id: "item.read", version: "0.1.0", handler: "items/read",
  visibility: "public", effects: [],
}]);
```

Each selection supplies its OpenVerb identity, effects, visibility, handler, and the successful HTTP status to map. An optional policy object and summary override are supported. The result includes the operation coordinates and a draft verb with input and output schemas checked using Ajv.

Parameters appear in separate `path`, `query`, `header`, and `cookie` objects. JSON request bodies use `body`. A selected response with no content maps to JSON null. A host-provided handler must implement serialization, authentication, HTTP requests, error handling and policy enforcement. The converter performs no HTTP calls.

The pilot supports standalone local JSON Pointer references and a common subset of JSON Schema accepted by the OpenVerb runtime's draft-07 validator. Unsupported keywords, circular references, and non-JSON media types selected for conversion raise errors. The converter does not implement full OpenAPI document validation. OpenAPI 3.0 nullable and exclusive numeric bounds are translated to compatible JSON Schema.

The packaged demo uses `@openverb/runtime@2.0.0-beta.3` and `@openverb/mcp@0.1.0` to register generated actions and call them using an in-memory MCP client. Install those packages alongside `@openverb/openapi` and run `node node_modules/@openverb/openapi/examples/demo.mjs`.
