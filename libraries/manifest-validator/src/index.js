import Ajv from "ajv";
import { isDeepStrictEqual } from "node:util";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";
const strings = (value) => Array.isArray(value) && value.every(text);
const pythonName = /^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$/;
const pointer = (value) => value.replaceAll("~", "~0").replaceAll("/", "~1");

function readManifest(manifest) {
  if (Array.isArray(manifest)) return { format: "runtime", verbs: manifest, prefix: "" };
  if (object(manifest) && Object.hasOwn(manifest, "verbs")) {
    return { format: "python", verbs: manifest.verbs, prefix: "/verbs" };
  }
  if (object(manifest) && Object.hasOwn(manifest, "id")) {
    return { format: "runtime", verbs: [manifest], prefix: null };
  }
  return { format: null, verbs: null, prefix: null };
}

function runtimeFields(verb, path, issue, ajv) {
  for (const field of ["id", "version", "summary", "handler"]) {
    if (!text(verb[field])) issue(path + "/" + field, "required_string", "Expected a nonempty string.");
  }
  if (verb.description !== undefined && typeof verb.description !== "string") {
    issue(path + "/description", "invalid_description", "Expected a string.");
  }
  if (!strings(verb.effects)) issue(path + "/effects", "invalid_effects", "Expected an array of effect names.");
  if (!["public", "internal", "admin"].includes(verb.visibility)) {
    issue(path + "/visibility", "invalid_visibility", "Expected public, internal, or admin.");
  }
  for (const field of ["inputSchema", "outputSchema"]) {
    if (!object(verb[field]) && typeof verb[field] !== "boolean") {
      issue(path + "/" + field, "invalid_schema", "Expected a JSON Schema object or boolean.");
      continue;
    }
    try {
      ajv.compile(verb[field]);
    } catch (error) {
      issue(path + "/" + field, "invalid_schema", error.message);
    }
  }
  if (verb.policy !== undefined && (!object(verb.policy) ||
      ["rolesAllowed", "plansAllowed"].some((key) => verb.policy[key] !== undefined && !strings(verb.policy[key])))) {
    issue(path + "/policy", "invalid_policy", "Expected a policy object with optional role and plan arrays.");
  }
  if (verb.billing !== undefined && (!object(verb.billing) ||
      (verb.billing.meterKey !== undefined && !text(verb.billing.meterKey)) ||
      (verb.billing.defaultDelta !== undefined && !Number.isFinite(verb.billing.defaultDelta)))) {
    issue(path + "/billing", "invalid_billing", "Expected billing metadata with an optional meter key and finite delta.");
  }
}

function pythonFields(verb, path, issue) {
  if (typeof verb.name !== "string" || !pythonName.test(verb.name)) {
    issue(path + "/name", "invalid_name", "Expected a dotted Python verb name.");
  }
  for (const field of ["description", "category"]) {
    if (!text(verb[field])) issue(path + "/" + field, "required_string", "Expected a nonempty string.");
  }
  for (const group of ["params", "returns"]) {
    if (!object(verb[group])) {
      issue(path + "/" + group, "invalid_fields", "Expected a named field object.");
      continue;
    }
    for (const [key, value] of Object.entries(verb[group])) {
      const fieldPath = path + "/" + group + "/" + pointer(key);
      if (!text(key) || !object(value) || !text(value.type) ||
          (group === "params" && typeof value.required !== "boolean")) {
        issue(fieldPath, "invalid_field", "Expected a field name, type, and required boolean for parameters.");
      }
    }
  }
}

/** Validate the shape and schema compilability of a single manifest. */
export function validateManifest(manifest) {
  const { format, verbs, prefix } = readManifest(manifest);
  const issues = [];
  const issue = (path, code, message) => issues.push({ path, code, message });
  if (format === "python") {
    for (const key of ["namespace", "version"]) {
      if (!text(manifest[key])) issue("/" + key, "required_string", "Expected a nonempty string.");
    }
  }
  if (!Array.isArray(verbs)) {
    issue(prefix ?? "", "invalid_manifest", "Expected runtime definitions or a Python library manifest.");
    return { valid: false, format, issues };
  }
  const seen = new Set();
  // A shared compiler mirrors the runtime's AJV settings and catches conflicting schema IDs.
  const ajv = new Ajv({ allErrors: true });
  for (const [index, verb] of verbs.entries()) {
    const path = prefix === null ? "" : prefix + "/" + index;
    if (!object(verb)) {
      issue(path, "invalid_verb", "Expected a verb object.");
      continue;
    }
    const id = format === "runtime" ? verb.id : verb.name;
    if (text(id)) {
      if (seen.has(id)) issue(path, "duplicate_verb", "Duplicate verb ID: " + id);
      seen.add(id);
    }
    if (format === "runtime") runtimeFields(verb, path, issue, ajv);
    else pythonFields(verb, path, issue);
  }
  return { valid: issues.length === 0, format, issues };
}

const equal = isDeepStrictEqual;

function pythonChanges(before, after, change) {
  for (const [name, oldField] of Object.entries(before.params)) {
    const field = Object.hasOwn(after.params, name) ? after.params[name] : undefined;
    if (!field) change("breaking", "parameter_removed", "/params/" + pointer(name));
    else {
      if (!oldField.required && field.required) change("breaking", "parameter_now_required", "/params/" + pointer(name));
      if (oldField.type !== field.type) change("review", "parameter_type_changed", "/params/" + pointer(name));
      const { description: _a, type: _b, required: _c, ...oldMetadata } = oldField;
      const { description: _d, type: _e, required: _f, ...metadata } = field;
      if (!equal(oldMetadata, metadata)) change("review", "parameter_metadata_changed", "/params/" + pointer(name));
    }
  }
  for (const [name, field] of Object.entries(after.params)) {
    if (!Object.hasOwn(before.params, name)) {
      change(field.required ? "breaking" : "compatible", "parameter_added", "/params/" + pointer(name));
    }
  }
  for (const [name, oldField] of Object.entries(before.returns)) {
    if (!Object.hasOwn(after.returns, name)) {
      change("breaking", "return_removed", "/returns/" + pointer(name));
      continue;
    }
    const { description: _a, ...oldContract } = oldField;
    const { description: _b, ...contract } = after.returns[name];
    if (!equal(oldContract, contract)) change("review", "return_changed", "/returns/" + pointer(name));
  }
  for (const name of Object.keys(after.returns)) {
    if (!Object.hasOwn(before.returns, name)) change("review", "return_added", "/returns/" + pointer(name));
  }
}

function runtimeChanges(before, after, change) {
  for (const field of ["inputSchema", "outputSchema"]) {
    if (!equal(before[field], after[field])) change("review", "schema_changed", "/" + field);
  }
  if (!equal([...new Set(before.effects)].sort(), [...new Set(after.effects)].sort())) {
    change("review", "effects_changed", "/effects");
  }
  if (before.visibility !== after.visibility) {
    change(before.visibility === "public" ? "breaking" : "review", "visibility_changed", "/visibility");
  }
  for (const field of ["handler", "policy", "billing"]) {
    if (!equal(before[field], after[field])) change("review", field + "_changed", "/" + field);
  }
}

/** Identify declared-contract changes, requiring review wherever compatibility is uncertain. */
export function compareManifests(previous, next) {
  for (const manifest of [previous, next]) {
    const report = validateManifest(manifest);
    if (!report.valid) {
      const error = new Error("Cannot compare an invalid manifest.");
      error.issues = report.issues;
      throw error;
    }
  }
  const before = readManifest(previous);
  const after = readManifest(next);
  if (before.format !== after.format) throw new Error("Compare manifests of the same format.");
  const changes = [];
  const add = (severity, code, verbId, path) => changes.push({ severity, code, verbId, path });
  const getId = (verb) => before.format === "runtime" ? verb.id : verb.name;
  const older = new Map(before.verbs.map((verb) => [getId(verb), verb]));
  const newer = new Map(after.verbs.map((verb) => [getId(verb), verb]));
  if (before.format === "python" && previous.namespace !== next.namespace) {
    add("breaking", "namespace_changed", null, "/namespace");
  }
  for (const [id, oldVerb] of older) {
    const verb = newer.get(id);
    if (!verb) {
      add("breaking", "verb_removed", id, "");
      continue;
    }
    const change = (severity, code, path) => add(severity, code, id, path);
    if (before.format === "runtime") {
      runtimeChanges(oldVerb, verb, change);
    } else {
      pythonChanges(oldVerb, verb, change);
    }
    const known = before.format === "runtime"
      ? ["id", "version", "summary", "description", "inputSchema", "outputSchema", "effects", "visibility", "handler", "policy", "billing"]
      : ["name", "description", "category", "params", "returns"];
    const unknown = (value) => Object.fromEntries(Object.entries(value).filter(([key]) => !known.includes(key)));
    if (!equal(unknown(oldVerb), unknown(verb))) change("review", "metadata_changed", "");
  }
  for (const id of newer.keys()) {
    if (!older.has(id)) add("compatible", "verb_added", id, "");
  }
  const status = changes.some((change) => change.severity === "breaking") ? "breaking"
    : changes.some((change) => change.severity === "review") ? "review" : "compatible";
  return { status, changes };
}
