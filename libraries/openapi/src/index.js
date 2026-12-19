import Ajv from "ajv";

const methods = new Set(["get", "post", "put", "patch", "delete", "head", "options", "trace"]);
const simpleKeywords = new Set([
  "type", "title", "description", "default", "examples", "example", "enum", "const",
  "required", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
  "minLength", "maxLength", "pattern", "minItems", "maxItems", "uniqueItems",
  "minProperties", "maxProperties", "additionalProperties",
]);
const schemaKeywords = new Set(["items", "allOf", "anyOf", "oneOf", "not"]);
const own = (object, key) => Object.hasOwn(object, key);
const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const objectSchema = (properties = {}, required = []) => ({ type: "object", properties, required, additionalProperties: false });

function object(value, label) {
  if (!isObject(value)) throw new TypeError(`Expected ${label} to be an object.`);
  return value;
}

function resolve(document, value, references) {
  if (!isObject(value) || !own(value, "$ref")) return { value, references };
  const ref = value.$ref;
  if (typeof ref !== "string" || !ref.startsWith("#/") || Object.keys(value).length !== 1) {
    throw new Error("Only standalone local JSON Pointer references are supported.");
  }
  if (references.includes(ref) || references.length >= 40) throw new Error(`Circular or overly deep reference: ${ref}`);
  const pointer = decodeURIComponent(ref.slice(2));
  let target = document;
  for (const segment of pointer.split("/")) {
    const key = segment.replace(/~1/g, "/").replace(/~0/g, "~");
    if (target === null || typeof target !== "object" || !own(target, key)) {
      throw new Error(`Unresolved reference: ${ref}`);
    }
    target = target[key];
  }
  return resolve(document, target, [...references, ref]);
}

function convertSchema(document, schema, references = [], depth = 0) {
  if (depth >= 40) throw new Error("Schema is too deeply nested.");
  const resolved = resolve(document, schema, references);
  const source = resolved.value;
  if (typeof source === "boolean" && document.openapi.startsWith("3.1.")) return source;
  object(source, "schema");
  const converted = {};
  const child = (value) => convertSchema(document, value, resolved.references, depth + 1);
  for (const [key, value] of Object.entries(source)) {
    if (key === "properties") {
      converted.properties = Object.fromEntries(Object.entries(object(value, "schema properties"))
        .map(([name, definition]) => [name, child(definition)]));
    } else if (key === "additionalProperties" && isObject(value)) {
      converted[key] = child(value);
    } else if (schemaKeywords.has(key)) {
      converted[key] = ["allOf", "anyOf", "oneOf"].includes(key) ? value.map(child) : child(value);
    } else if (key === "nullable" && document.openapi.startsWith("3.0.")) {
      if (typeof value !== "boolean" || typeof source.type !== "string") throw new Error("Nullable requires an explicit type.");
    } else if (key === "example") {
      converted.examples ??= [structuredClone(value)];
    } else if (simpleKeywords.has(key)) {
      converted[key] = structuredClone(value);
    } else {
      throw new Error(`Unsupported schema keyword: ${key}`);
    }
  }
  if (source.nullable === true) converted.type = [source.type, "null"];
  if (document.openapi.startsWith("3.0.")) {
    for (const [exclusive, bound] of [["exclusiveMinimum", "minimum"], ["exclusiveMaximum", "maximum"]]) {
      if (!own(source, exclusive)) continue;
      if (typeof source[exclusive] !== "boolean") throw new Error(`Expected boolean ${exclusive}`);
      delete converted[exclusive];
      if (source[exclusive]) {
        if (typeof source[bound] !== "number") throw new Error(`${exclusive} requires ${bound}`);
        converted[exclusive] = source[bound];
        delete converted[bound];
      }
    }
  }
  return converted;
}

function parameterGroups(document, path, pathItem, operation) {
  const parameters = new Map();
  for (const list of [pathItem.parameters ?? [], operation.parameters ?? []]) {
    if (!Array.isArray(list)) throw new TypeError("Expected parameter arrays.");
    const seen = new Set();
    for (const raw of list) {
      const { value: parameter } = resolve(document, raw, []);
      object(parameter, "parameter");
      if (!["path", "query", "header", "cookie"].includes(parameter.in) ||
          typeof parameter.name !== "string" || !parameter.name ||
          (parameter.required !== undefined && typeof parameter.required !== "boolean")) {
        throw new Error("Expected a named OpenAPI parameter with a valid location.");
      }
      if (parameter.in === "header" && ["authorization", "cookie", "content-type", "accept"].includes(parameter.name.toLowerCase())) {
        throw new Error("Authentication and content negotiation headers belong in the host adapter.");
      }
      if (parameter.in === "path" && parameter.required !== true) {
        throw new Error(`Path parameter must be required: ${parameter.name}`);
      }
      if (!own(parameter, "schema") || own(parameter, "content")) throw new Error("Only schema-based parameters are supported.");
      const key = JSON.stringify([parameter.in, parameter.in === "header" ? parameter.name.toLowerCase() : parameter.name]);
      if (seen.has(key)) throw new Error(`Duplicate parameter: ${parameter.name}`);
      seen.add(key);
      parameters.set(key, parameter);
    }
  }

  const groups = new Map();
  for (const parameter of parameters.values()) {
    const group = groups.get(parameter.in) ?? { properties: [], required: [] };
    group.properties.push([parameter.name, convertSchema(document, parameter.schema)]);
    if (parameter.required) group.required.push(parameter.name);
    groups.set(parameter.in, group);
  }
  const placeholders = [...path.matchAll(/\{([^{}]+)\}/g)].map((match) => match[1]);
  const pathNames = new Set(groups.get("path")?.required ?? []);
  if (placeholders.some((name) => !pathNames.has(name)) || pathNames.size !== new Set(placeholders).size) {
    throw new Error("Path parameters must match the path template.");
  }
  return groups;
}

function jsonContent(document, value, label) {
  const content = object(value.content, `${label} content`);
  if (!own(content, "application/json")) throw new Error(`${label} requires application/json content.`);
  const media = object(content["application/json"], `${label} media type`);
  if (!own(media, "schema")) throw new Error(`${label} requires a schema.`);
  return convertSchema(document, media.schema);
}

function requireString(value, label) {
  if (typeof value !== "string" || !value.trim()) throw new TypeError(`Expected ${label}.`);
  return value;
}

export function convertOpenApiOperations(document, selections) {
  object(document, "OpenAPI document");
  if (typeof document.openapi !== "string" || !/^3\.[01]\.\d+$/.test(document.openapi)) {
    throw new Error("Expected an OpenAPI 3.0 or 3.1 document.");
  }
  if (document.jsonSchemaDialect && document.jsonSchemaDialect !== "https://spec.openapis.org/oas/3.1/dialect/base") {
    throw new Error("Unsupported custom JSON Schema dialect.");
  }
  const paths = object(document.paths, "OpenAPI paths");
  if (!Array.isArray(selections) || !selections.length) throw new Error("Select at least one operation.");
  const ids = new Set();
  const ajv = new Ajv({ allErrors: true });
  return selections.map((selection) => {
    const { path, method, id, version, handler, effects, visibility, responseStatus, policy, summary } = selection;
    if (typeof path !== "string" || !path.startsWith("/") || !methods.has(method) || !own(paths, path)) {
      throw new Error("Select an existing path and lowercase HTTP method.");
    }
    if (!/^[A-Za-z0-9_.-]{1,128}$/.test(requireString(id, "verb ID")) || ids.has(id)) {
      throw new Error(`Invalid or duplicate verb ID: ${id}`);
    }
    ids.add(id);
    requireString(version, "verb version");
    requireString(handler, "host handler");
    if (!Array.isArray(effects) || effects.some((effect) => typeof effect !== "string" || !effect.trim()) ||
        !["public", "internal", "admin"].includes(visibility)) {
      throw new Error("Declare effects and visibility explicitly.");
    }

    const pathItem = object(resolve(document, paths[path], []).value, "path item");
    if (!own(pathItem, method)) throw new Error(`Operation not found: ${method} ${path}`);
    const operation = object(pathItem[method], "operation");
    const groups = parameterGroups(document, path, pathItem, operation);
    const properties = [];
    const required = [];
    for (const [location, group] of groups) {
      properties.push([location, objectSchema(Object.fromEntries(group.properties), group.required)]);
      if (group.required.length) required.push(location);
    }
    if (operation.requestBody !== undefined) {
      const body = object(resolve(document, operation.requestBody, []).value, "request body");
      properties.push(["body", jsonContent(document, body, "Request body")]);
      if (body.required === true) required.push("body");
      else if (body.required !== undefined && body.required !== false) throw new Error("Invalid required request body flag.");
    }

    const responses = object(operation.responses, "operation responses");
    if (typeof responseStatus !== "string" || !/^2\d\d$/.test(responseStatus) || !own(responses, responseStatus)) {
      throw new Error("Select an explicit successful response status.");
    }
    const response = object(resolve(document, responses[responseStatus], []).value, "response");
    const inputSchema = objectSchema(Object.fromEntries(properties), required);
    const outputSchema = response.content === undefined ? { type: "null" } : jsonContent(document, response, "Response");
    // Use the same default JSON Schema validator configuration as OpenVerb runtime.
    ajv.compile(inputSchema);
    ajv.compile(outputSchema);
    const verb = {
      id, version, handler, effects: [...effects], visibility,
      summary: requireString(summary ?? operation.summary ?? operation.operationId ?? `${method.toUpperCase()} ${path}`, "summary"),
      ...(typeof operation.description === "string" ? { description: operation.description } : {}),
      inputSchema, outputSchema,
      ...(policy === undefined ? {} : { policy: structuredClone(object(policy, "policy")) }),
    };
    return { verb, operation: { path, method, responseStatus, operationId: operation.operationId ?? null } };
  });
}
