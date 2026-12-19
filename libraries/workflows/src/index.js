import { readFileSync } from "node:fs";
import Ajv from "ajv";
import { parseOV, resolveVariables } from "@openverb/format";
import { createRuntime } from "@openverb/runtime";
import { validateManifest } from "@openverb/manifest-validator";

const schema = JSON.parse(readFileSync(new URL("../schema/ov.schema.json", import.meta.url), "utf8"));
const validateDocument = new Ajv({ allErrors: true }).compile(schema);
const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";
const reserved = new Set(["__proto__", "constructor", "prototype"]);
const aliasName = /^[A-Za-z_][A-Za-z0-9_-]*$/;

function assertJson(value, ancestors = new Set()) {
  if (value === null || typeof value === "string" || typeof value === "boolean" || Number.isFinite(value)) return;
  if (typeof value !== "object" || ancestors.has(value) ||
      (!Array.isArray(value) && ![Object.prototype, null].includes(Object.getPrototypeOf(value)))) {
    throw new TypeError("Workflow values must be acyclic JSON data.");
  }
  ancestors.add(value);
  for (const [key, child] of Object.entries(value)) {
    if (reserved.has(key)) throw new TypeError("Reserved object key: " + key);
    assertJson(child, ancestors);
  }
  ancestors.delete(value);
}

function references(value) {
  if (typeof value === "string") {
    const matches = [...value.matchAll(/\$\{([^}]+)\}/g)];
    if (value.replace(/\$\{[^}]+\}/g, "").includes("${")) {
      throw new Error("Malformed variable reference.");
    }
    return matches.map((match) => match[1]);
  }
  if (value !== null && typeof value === "object") return Object.values(value).flatMap(references);
  return [];
}

function pathParts(path) {
  const parts = path.split(".");
  if (parts.some((part) => !part || reserved.has(part) || /\s/.test(part))) {
    throw new Error("Invalid variable path: " + path);
  }
  return parts;
}

function getPath(scope, path) {
  let value = scope;
  for (const part of pathParts(path)) {
    if (value === null || typeof value !== "object" || !Object.hasOwn(value, part)) {
      throw new Error("Unresolved variable: " + path);
    }
    value = value[part];
  }
  return value;
}

const operand = String.raw`(?:\$\{[^}]+\}|"(?:[^"\\]|\\.)*"|'[^']*'|true|false|null|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)`;
const expression = new RegExp(`^(${operand})(?:\\s*(===|!==|==|!=|>=|<=|>|<)\\s*(${operand}))?$`);

function parseCondition(condition) {
  let source = condition.trim();
  if (!source) return null;
  let negated = false;
  while (source.startsWith("!")) {
    negated = !negated;
    source = source.slice(1).trim();
  }
  const match = source.match(expression);
  if (!match) throw new Error("Unsupported condition: " + condition);
  const [, left, operator, right] = match;
  for (const token of [left, right]) {
    if (token !== undefined && !token.startsWith("${")) {
      const literal = operandValue(token, {});
      if (typeof literal === "number" && !Number.isFinite(literal)) throw new Error("Condition number must be finite.");
    }
  }
  return { negated, left, operator, right };
}

function operandValue(token, scope) {
  const ref = token.match(/^\$\{([^}]+)\}$/);
  if (ref) return getPath(scope, ref[1]);
  if (token.startsWith("'")) return token.slice(1, -1);
  return JSON.parse(token);
}

function truthy(value) {
  if (typeof value === "string") return !["", "false", "0", "null"].includes(value.trim().toLowerCase());
  if (Array.isArray(value)) return value.length > 0;
  return Boolean(value);
}

function evaluateCondition(condition, scope) {
  if (!condition) return true;
  const left = operandValue(condition.left, scope);
  let result;
  if (!condition.operator) result = truthy(left);
  else {
    const right = operandValue(condition.right, scope);
    if (["==", "===", "!=", "!=="].includes(condition.operator)) {
      const equal = left === right;
      result = condition.operator === "==" || condition.operator === "===" ? equal : !equal;
    } else {
      if (!Number.isFinite(left) || !Number.isFinite(right)) throw new Error("Ordering conditions require finite numbers.");
      switch (condition.operator) {
        case ">": result = left > right; break;
        case ">=": result = left >= right; break;
        case "<": result = left < right; break;
        default: result = left <= right;
      }
    }
  }
  return condition.negated ? !result : result;
}

function grants(permissions, effect) {
  return permissions.some((permission) => permission === "*" || permission === effect ||
    (permission.endsWith(".*") ? effect.startsWith(permission.slice(0, -1)) : effect.startsWith(permission + ".")));
}

function prepare(document, declared, inputs, availableLibraries) {
  const doc = typeof document === "string" ? parseOV(document) : structuredClone(document);
  assertJson(doc);
  if (!validateDocument(doc)) {
    throw new Error("Invalid .ov document: " + new Ajv().errorsText(validateDocument.errors));
  }
  if (!object(inputs)) throw new TypeError("Workflow inputs must be an object.");
  assertJson(inputs);
  const values = structuredClone(inputs);
  for (const [name, definition] of Object.entries(doc.inputs ?? {})) {
    if (!Object.hasOwn(values, name) && Object.hasOwn(definition, "default")) values[name] = definition.default;
  }
  if (!Array.isArray(availableLibraries) || !availableLibraries.every(text)) {
    throw new TypeError("availableLibraries must contain host-provided library identifiers.");
  }
  for (const library of doc.requires?.libraries ?? []) {
    if (!availableLibraries.includes(library)) throw new Error("Required library is unavailable: " + library);
  }

  const aliases = new Set();
  const conditions = [];
  for (const action of doc.actions) {
    if (!declared.has(action.verb)) throw new Error("Unknown runtime verb: " + action.verb);
    const condition = parseCondition(action.condition ?? "");
    conditions.push(condition);
    const paths = references(action.params ?? {});
    for (const token of [condition?.left, condition?.right]) {
      if (token?.startsWith("${")) paths.push(...references(token));
    }
    for (const path of paths) {
      const [root, alias] = pathParts(path);
      if (root === "inputs" || (root === "step_returns" && (alias === undefined || aliases.has(alias))) || aliases.has(root)) continue;
      throw new Error("Unknown or forward variable reference: " + path);
    }
    if (action.returns !== undefined) {
      const name = action.returns;
      if (!aliasName.test(name) || reserved.has(name) || ["inputs", "step_returns"].includes(name) || aliases.has(name)) {
        throw new Error("Invalid or duplicate return name: " + name);
      }
      aliases.add(name);
    }
  }
  return { doc, values, conditions };
}

/** Create a host-owned runtime with fresh execution boundaries for the beta runtime. */
export function createWorkflowRuntime(config) {
  if (typeof config?.policy !== "function") throw new TypeError("Supply the host runtime policy.");
  const runtime = createRuntime(config);
  return {
    introspect: () => runtime.introspect(),
    execute: (request) => createRuntime(config).execute(request),
  };
}

/** Execute an .ov document in order, stopping at the first blocked, denied, or failed action. */
export async function runWorkflow({ document, runtime, inputs = {}, actor, context = {}, availableLibraries = [] }) {
  if (typeof runtime?.execute !== "function" || typeof runtime?.introspect !== "function" ||
      !object(actor) || !text(actor.id) || !["user", "ai", "service", "system"].includes(actor.type) || !object(context)) {
    throw new TypeError("Supply a host runtime, actor, and context.");
  }
  assertJson(actor);
  assertJson(context);
  const definitions = structuredClone(await runtime.introspect());
  if (!Array.isArray(definitions) || !validateManifest(definitions).valid) {
    throw new Error("Runtime introspection must supply valid OpenVerb definitions.");
  }
  const declared = new Map(definitions.map((verb) => [verb.id, verb]));
  const { doc, values, conditions } = prepare(document, declared, inputs, availableLibraries);
  const ajv = new Ajv({ allErrors: true });
  const validators = new Map();
  for (const id of new Set(doc.actions.map((action) => action.verb))) {
    const verb = declared.get(id);
    validators.set(id, { input: ajv.compile(verb.inputSchema), output: ajv.compile(verb.outputSchema) });
  }
  const outputs = {};
  const steps = doc.actions.map((action, index) => ({ index, verbId: action.verb, status: "not_run", receipt: null }));
  const receiptIds = new Set();

  for (const [index, action] of doc.actions.entries()) {
    const step = steps[index];
    try {
      const scope = { inputs: values, ...outputs, step_returns: outputs };
      if (!evaluateCondition(conditions[index], scope)) {
        step.status = "skipped";
        continue;
      }
      const effects = declared.get(action.verb).effects;
      if (doc.permissions !== undefined && effects.some((effect) => !grants(doc.permissions, effect))) {
        step.status = "blocked";
        step.error = "Workflow permissions do not declare all verb effects.";
        return { status: step.status, steps, outputs };
      }
      for (const path of references(action.params ?? {})) getPath(scope, path);
      const params = structuredClone(resolveVariables(action.params ?? {}, values, { ...outputs, step_returns: outputs }));
      assertJson(params);
      const validation = validators.get(action.verb);
      if (!validation.input(params)) throw new Error("Input schema validation failed: " + ajv.errorsText(validation.input.errors));
      const response = await runtime.execute({ verbId: action.verb, args: params, actor: structuredClone(actor), context: structuredClone(context) });
      step.receipt = structuredClone(response?.receipt ?? null);
      const receipt = step.receipt;
      const status = response?.ok === true ? "ok"
        : response?.ok === false && response.denied === true ? "denied"
          : response?.ok === false ? "error" : null;
      if (!object(receipt) || !text(receipt.executionId) || receiptIds.has(receipt.executionId) ||
          receipt.verbId !== action.verb || receipt.verbVersion !== declared.get(action.verb).version ||
          receipt.actorId !== actor.id || receipt.tenantId !== (context.tenantId || "local") || receipt.status !== status || !status) {
        throw new Error("Invalid or duplicate runtime execution receipt.");
      }
      receiptIds.add(receipt.executionId);
      step.status = status;
      if (status !== "ok") {
        step.error = status === "denied" ? response.reason?.message ?? "Policy denied." : response.error ?? "Execution failed.";
        if (status === "denied" && text(response.reason?.code)) step.code = response.reason.code;
        return { status, steps, outputs };
      }
      if (!validation.output(response.result)) {
        throw new Error("Output schema validation failed: " + ajv.errorsText(validation.output.errors));
      }
      assertJson(response.result);
      step.result = structuredClone(response.result);
      if (action.returns !== undefined) outputs[action.returns] = structuredClone(response.result);
    } catch (error) {
      step.status = "error";
      step.error = error instanceof Error ? error.message : String(error);
      return { status: "error", steps, outputs };
    }
  }
  return { status: "ok", steps, outputs };
}
