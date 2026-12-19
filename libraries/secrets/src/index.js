import { createRuntime } from "@openverb/runtime";
import { validateManifest } from "@openverb/manifest-validator";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";
const bindingKey = (verbId, verbVersion, alias) => JSON.stringify([verbId, verbVersion, alias]);

/** Resolve only explicitly configured environment-variable names, at access time. */
export function createEnvironmentSecretProvider({ variables, environment = process.env }) {
  if (!object(variables) || !object(environment) ||
      !Object.entries(variables).every(([key, name]) => text(key) && text(name))) {
    throw new TypeError("Supply an explicit environment variable mapping.");
  }
  const allowed = new Map(Object.entries(variables));
  return ({ key }) => {
    const name = allowed.get(key);
    return name !== undefined && Object.hasOwn(environment, name) ? environment[name] : undefined;
  };
}

function contains(value, values, seen = new Set()) {
  if (values.size === 0) return false;
  if (typeof value === "string") return [...values].some((secret) => value.includes(secret));
  if (value === null || typeof value !== "object" || seen.has(value)) return false;
  seen.add(value);
  if (ArrayBuffer.isView(value)) {
    return contains(Buffer.from(value.buffer, value.byteOffset, value.byteLength).toString("utf8"), values, seen);
  }
  if (value instanceof ArrayBuffer) return contains(Buffer.from(value).toString("utf8"), values, seen);
  if (value instanceof Map) return [...value].some((entry) => contains(entry, values, seen));
  if (value instanceof Set) return [...value].some((entry) => contains(entry, values, seen));
  if (value instanceof Error && [value.message, value.stack, value.cause].some((item) => contains(item, values, seen))) return true;
  return Object.entries(value).some(([key, item]) => contains(key, values, seen) || contains(item, values, seen));
}

/** Resolve host-defined aliases only within a specific authorized verb invocation. */
export class SecretResolver {
  #providers = new Map();
  #bindings = new Map();
  #authorize;
  #onAccess;

  constructor({ providers, bindings, authorize, onAccess }) {
    if (!Array.isArray(providers) || !Array.isArray(bindings) || typeof authorize !== "function" ||
        (onAccess !== undefined && typeof onAccess !== "function")) {
      throw new TypeError("Supply secret providers, explicit bindings, and an authorization callback.");
    }
    for (const provider of providers) {
      if (!object(provider) || !text(provider.id) || typeof provider.resolve !== "function" || this.#providers.has(provider.id)) {
        throw new TypeError("Provider IDs must be unique and have a resolver.");
      }
      this.#providers.set(provider.id, provider.resolve);
    }
    for (const binding of bindings) {
      if (!object(binding) || ![binding.verbId, binding.verbVersion, binding.alias, binding.key, binding.providerId].every(text) ||
          !this.#providers.has(binding.providerId)) throw new TypeError("Invalid secret binding.");
      const id = bindingKey(binding.verbId, binding.verbVersion, binding.alias);
      if (this.#bindings.has(id)) throw new TypeError("Duplicate secret alias for a verb version.");
      this.#bindings.set(id, structuredClone(binding));
    }
    this.#authorize = authorize;
    this.#onAccess = onAccess;
  }

  #audit(metadata, status) {
    try {
      if (this.#onAccess) Promise.resolve(this.#onAccess({ ...metadata, status })).catch(() => {});
    } catch {
      // Audit callbacks receive metadata only and cannot expose or change the secret access result.
    }
  }

  openScope({ verb, actor, context }) {
    if (!text(verb?.id) || !text(verb?.version) || !text(actor?.id) || !object(context)) {
      throw new TypeError("Expected a verb, host actor, and context.");
    }
    const definition = structuredClone(verb);
    const identity = structuredClone(actor);
    const hostContext = structuredClone(context);
    const values = new Set();
    let active = true;
    const use = async (alias, callback) => {
      if (!active) throw new Error("Secret scope is closed.");
      if (!text(alias) || typeof callback !== "function") throw new TypeError("Supply a secret alias and callback.");
      const binding = this.#bindings.get(bindingKey(definition.id, definition.version, alias));
      const metadata = { verbId: definition.id, verbVersion: definition.version, alias: binding ? alias : null,
        actorId: identity.id, tenantId: hostContext.tenantId || "local" };
      if (!binding) {
        this.#audit(metadata, "denied");
        throw new Error("Secret access denied.");
      }
      let authorized;
      try {
        authorized = await this.#authorize({ verb: structuredClone(definition), actor: structuredClone(identity),
          context: structuredClone(hostContext), alias, providerId: binding.providerId });
      } catch {
        this.#audit(metadata, "denied");
        throw new Error("Secret authorization failed.");
      }
      if (!active || authorized !== true) {
        this.#audit(metadata, "denied");
        throw new Error("Secret access denied.");
      }
      let value;
      try {
        value = await this.#providers.get(binding.providerId)({ key: binding.key, actor: structuredClone(identity),
          context: structuredClone(hostContext), verb: structuredClone(definition), alias });
      } catch {
        this.#audit(metadata, "unavailable");
        throw new Error("Secret resolution failed.");
      }
      if (!active || typeof value !== "string" || value.length === 0) {
        this.#audit(metadata, "unavailable");
        throw new Error("Secret unavailable.");
      }
      values.add(value);
      this.#audit(metadata, "granted");
      return await callback(value);
    };

    return {
      adapter: Object.freeze({ use }),
      containsSecret: (value) => !active || contains(value, values),
      close() {
        active = false;
        values.clear();
      },
    };
  }
}

/** Bind secret aliases to real runtime handlers after ordinary OpenVerb policy authorization. */
export function createSecretRuntime({ resolver, ...config }) {
  if (!(resolver instanceof SecretResolver) || !Array.isArray(config.verbs) || !object(config.handlers) ||
      typeof config.policy !== "function" || (config.adapters && Object.hasOwn(config.adapters, "secrets"))) {
    throw new TypeError("Provide a resolver and runtime config with an available secrets adapter name.");
  }
  const verbs = structuredClone(config.verbs);
  if (!validateManifest(verbs).valid) throw new TypeError("Invalid OpenVerb runtime definitions.");
  const index = new Map(verbs.map((verb) => [verb.id, verb]));
  const handlers = { ...config.handlers };
  const runtimeConfig = { ...config, verbs, handlers };

  return {
    introspect: () => structuredClone(verbs),
    execute(request) {
      const reviewed = structuredClone(request);
      const verb = index.get(reviewed?.verbId);
      const handler = verb && Object.hasOwn(handlers, verb.handler) ? handlers[verb.handler] : undefined;
      if (typeof handler !== "function") return createRuntime(runtimeConfig).execute(reviewed);
      return createRuntime({
        ...runtimeConfig,
        handlers: {
          ...handlers,
          [verb.handler]: async (context, args) => {
            const scope = resolver.openScope({ verb, actor: context.actor, context: context.context });
            const blocked = (value) => {
              try {
                return scope.containsSecret(value);
              } catch {
                return true;
              }
            };
            try {
              const result = await handler({
                ...context, adapters: { ...context.adapters, secrets: scope.adapter },
                logger: {
                  info: (message, meta) => { if (!blocked([message, meta])) context.logger.info(message, meta); },
                  error: (message, meta) => { if (!blocked([message, meta])) context.logger.error(message, meta); },
                },
                emitEvent: (event) => {
                  if (blocked(event)) throw new Error("Secret-bearing event blocked.");
                  context.emitEvent(event);
                },
              }, args);
              if (blocked(result)) throw new Error("Secret-bearing result blocked.");
              return result;
            } catch (error) {
              if (blocked(error)) throw new Error("Secret-bearing handler error blocked.");
              throw error;
            } finally {
              scope.close();
            }
          },
        },
      }).execute(reviewed);
    },
  };
}
