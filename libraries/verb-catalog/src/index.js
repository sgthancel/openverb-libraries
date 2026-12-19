import { readFileSync } from "node:fs";
import { createRuntime } from "@openverb/runtime";

const manifest = new URL("../verbs.json", import.meta.url);
const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim().length > 0;
const visibilityValues = ["public", "internal", "admin"];
const formats = ["runtime", "python"];

export function loadVerbCatalogVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

function readSource(source) {
  if (!object(source) || !text(source.id)) throw new TypeError("Each source needs a nonempty ID.");
  const definition = source.manifest;
  if (Array.isArray(definition)) return { format: "runtime", namespace: null, verbs: definition };
  if (object(definition) && text(definition.namespace) && text(definition.version) && Array.isArray(definition.verbs)) {
    return { format: "python", namespace: definition.namespace, version: definition.version, verbs: definition.verbs };
  }
  if (object(definition) && text(definition.id)) return { format: "runtime", namespace: null, verbs: [definition] };
  throw new TypeError("Expected runtime verb definitions or a Python library manifest.");
}

function readVerb(source, library, verb) {
  if (!object(verb)) throw new TypeError("Expected verb definition object.");
  if (library.format === "runtime") {
    if (!text(verb.id) || !text(verb.version) || !text(verb.summary) || !text(verb.handler) ||
        !Object.hasOwn(verb, "inputSchema") || !Object.hasOwn(verb, "outputSchema") ||
        ![verb.inputSchema, verb.outputSchema].every((schema) => object(schema) || typeof schema === "boolean") ||
        !Array.isArray(verb.effects) || !verb.effects.every(text) || !visibilityValues.includes(verb.visibility) ||
        (verb.description !== undefined && typeof verb.description !== "string")) {
      throw new TypeError("Invalid OpenVerb runtime definition.");
    }
    return { source, format: library.format, id: verb.id, version: verb.version, summary: verb.summary,
      description: verb.description ?? null, category: null, visibility: verb.visibility, effects: verb.effects,
      definition: verb };
  }
  if (!text(verb.name) || !text(verb.description) || !text(verb.category) ||
      !object(verb.params) || !object(verb.returns) ||
      !Object.values(verb.params).every((param) => object(param) && text(param.type) && typeof param.required === "boolean") ||
      !Object.values(verb.returns).every((field) => object(field) && text(field.type))) {
    throw new TypeError("Invalid OpenVerb Python definition.");
  }
  return { source, format: library.format, id: verb.name, version: library.version, summary: verb.description,
    description: verb.description, category: verb.category, visibility: null, effects: null, definition: verb };
}

function summary(entry) {
  const { definition, ...metadata } = entry;
  return metadata;
}

export function createVerbCatalog({ sources }) {
  if (!Array.isArray(sources)) throw new TypeError("Provide a sources array.");
  const entries = [];
  const libraries = new Map();
  for (const source of structuredClone(sources)) {
    const library = readSource(source);
    if (libraries.has(source.id)) throw new Error("Duplicate catalog source: " + source.id);
    const keys = new Set();
    for (const verb of library.verbs) {
      const entry = readVerb(source.id, library, verb);
      const key = JSON.stringify([entry.id, entry.version]);
      if (keys.has(key)) throw new Error("Duplicate verb and version in source: " + entry.id);
      keys.add(key);
      entries.push(entry);
    }
    libraries.set(source.id, { source: source.id, format: library.format, namespace: library.namespace,
      verbCount: keys.size });
  }

  return {
    listSources() {
      return structuredClone([...libraries.values()]);
    },
    search({ query = "", source, format, visibility, effect, category, limit = 50, offset = 0 } = {}) {
      if (typeof query !== "string" || ![source, effect, category].every((value) => value === undefined || text(value)) ||
          (format !== undefined && !formats.includes(format)) ||
          (visibility !== undefined && ![...visibilityValues, "unspecified"].includes(visibility)) ||
          !Number.isInteger(limit) || limit < 1 || limit > 100 ||
          !Number.isSafeInteger(offset) || offset < 0) {
        throw new TypeError("Invalid catalog search options.");
      }
      const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
      const matches = entries.filter((entry) => {
        if ((source !== undefined && entry.source !== source) || (format !== undefined && entry.format !== format) ||
            (visibility !== undefined && (entry.visibility ?? "unspecified") !== visibility) ||
            (effect !== undefined && !entry.effects?.includes(effect)) ||
            (category !== undefined && entry.category !== category)) return false;
        const content = [entry.source, entry.id, entry.summary, entry.description, entry.category, ...(entry.effects ?? [])]
          .filter(Boolean).join(" ").toLowerCase();
        return terms.every((term) => content.includes(term));
      });
      return { total: matches.length, entries: structuredClone(matches.slice(offset, offset + limit).map(summary)) };
    },
    describe({ source, id, version }) {
      if (!text(source) || !text(id) || !text(version)) throw new TypeError("Supply a source, verb ID, and version.");
      const entry = entries.find((item) => item.source === source && item.id === id && item.version === version);
      return structuredClone(entry ?? null);
    },
  };
}

/** Bind catalog metadata operations to the published OpenVerb runtime. */
export function createVerbCatalogRuntime({ sources, policy, onReceipt, onEvent }) {
  if (typeof policy !== "function") throw new TypeError("Expected a host OpenVerb policy function.");
  const catalog = createVerbCatalog({ sources });
  const config = {
    verbs: loadVerbCatalogVerbs(), policy, onReceipt, onEvent,
    handlers: {
      "verb-catalog/list_sources": async () => ({ sources: catalog.listSources() }),
      "verb-catalog/search": async (_context, args) => catalog.search(args),
      "verb-catalog/describe": async (_context, args) => ({ entry: catalog.describe(args) }),
    },
  };
  return {
    introspect: loadVerbCatalogVerbs,
    // Each invocation needs an independent receipt and event stream in the runtime beta.
    execute: (request) => createRuntime(config).execute(request),
  };
}
