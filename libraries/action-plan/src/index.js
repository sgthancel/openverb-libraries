import Ajv from "ajv";

const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const text = value => typeof value === "string" && value.trim().length > 0;
const reserved = new Set(["__proto__", "prototype", "constructor"]);

function snapshot(value, ancestors = new Set()) {
  if (value === null || typeof value === "boolean" || Number.isFinite(value)) return value;
  if (typeof value === "string") {
    if (value.includes("${")) throw new TypeError("Resolve workflow variables before review.");
    return value;
  }
  if (typeof value !== "object" || ancestors.has(value)) throw new TypeError("Expected acyclic JSON arguments.");
  ancestors.add(value);
  let copy;
  if (Array.isArray(value)) {
    copy = Array.from(value, item => snapshot(item, ancestors));
  } else {
    if (![Object.prototype, null].includes(Object.getPrototypeOf(value))) {
      throw new TypeError("Expected plain JSON objects.");
    }
    copy = Object.fromEntries(Object.entries(value).map(([key, item]) => {
      if (reserved.has(key)) throw new TypeError("Reserved argument key: " + key);
      return [key, snapshot(item, ancestors)];
    }));
  }
  ancestors.delete(value);
  return Object.freeze(copy);
}

/** Describe selected concrete actions without calling a runtime or a handler. */
export function createActionPlan({ actions, definitions }) {
  if (!Array.isArray(actions) || actions.length === 0 || !Array.isArray(definitions)) {
    throw new TypeError("Provide concrete actions and their verb definitions.");
  }
  const ajv = new Ajv({ strict: false, validateFormats: false });
  const contracts = new Map();
  for (const definition of definitions) {
    if (!object(definition) || !text(definition.id) || contracts.has(definition.id) ||
        !object(definition.inputSchema) || !Array.isArray(definition.effects) ||
        !definition.effects.every(text)) {
      throw new TypeError("Expected unique OpenVerb IDs, input schemas and declared effects.");
    }
    for (const flag of ["requires_confirmation", "destructive"]) {
      if (Object.hasOwn(definition, flag) && typeof definition[flag] !== "boolean") {
        throw new TypeError("Invalid confirmation flag for " + definition.id);
      }
    }
    contracts.set(definition.id, definition);
  }
  const validators = new Map();
  const steps = Array.from(actions, (action, index) => {
    if (!object(action) || !text(action.verb) || !Object.hasOwn(action, "params") ||
        !object(action.params) || Object.keys(action).some(key => !["verb", "params"].includes(key))) {
      throw new TypeError("Step " + (index + 1) + " must contain only a verb and concrete params.");
    }
    const definition = contracts.get(action.verb);
    if (!definition) throw new Error("Unknown verb: " + action.verb);
    const args = snapshot(action.params);
    if (!validators.has(action.verb)) validators.set(action.verb, ajv.compile(definition.inputSchema));
    const validate = validators.get(action.verb);
    if (!validate(args)) throw new TypeError("Invalid arguments for " + action.verb + ": " + ajv.errorsText(validate.errors));
    return Object.freeze({
      step: index + 1,
      verbId: action.verb,
      version: definition.version ?? null,
      args,
      effects: Object.freeze([...definition.effects]),
      requiresConfirmation: definition.requires_confirmation === true || definition.destructive === true,
    });
  });
  return Object.freeze({ steps: Object.freeze(steps) });
}
