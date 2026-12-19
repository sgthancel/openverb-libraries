import { createHash, randomUUID } from "node:crypto";
import { createRuntime } from "@openverb/runtime";
import Ajv from "ajv";
import { validateManifest } from "@openverb/manifest-validator";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";
const actorTypes = ["user", "ai", "service", "system"];

function canonical(value, ancestors = new Set()) {
  if (value === null || typeof value === "string" || typeof value === "boolean") return JSON.stringify(value);
  if (typeof value === "number" && Number.isFinite(value)) return Object.is(value, -0) ? "-0" : JSON.stringify(value);
  if (typeof value !== "object" || ancestors.has(value) || Object.getOwnPropertySymbols(value).length ||
      (!Array.isArray(value) && ![Object.prototype, null].includes(Object.getPrototypeOf(value)))) {
    throw new TypeError("Approval data must be acyclic JSON values.");
  }
  ancestors.add(value);
  let result;
  if (Array.isArray(value)) {
    const keys = Object.keys(value);
    if (keys.length !== value.length || keys.some((key, index) => key !== String(index))) {
      throw new TypeError("Approval arrays must contain dense JSON values.");
    }
    result = "[" + value.map((child) => canonical(child, ancestors)).join(",") + "]";
  } else {
    result = "{" + Object.keys(value).sort().map((key) => JSON.stringify(key) + ":" + canonical(value[key], ancestors)).join(",") + "}";
  }
  ancestors.delete(value);
  return result;
}

function snapshot(value) {
  canonical(value);
  const cloned = structuredClone(value);
  canonical(cloned);
  return cloned;
}

function validActor(actor) {
  return object(actor) && text(actor.id) && actorTypes.includes(actor.type) &&
    (actor.roles === undefined || (Array.isArray(actor.roles) && actor.roles.every(text)));
}

function requestSnapshot(request) {
  if (!object(request) || !text(request.verbId) || !Object.hasOwn(request, "args") ||
      !validActor(request.actor) || !object(request.context) ||
      (request.context.tenantId !== undefined && !text(request.context.tenantId))) {
    throw new TypeError("Supply a verb ID, JSON arguments, actor and context.");
  }
  return snapshot({ verbId: request.verbId, args: request.args, actor: request.actor, context: request.context });
}

function binding(verb, request) {
  if (!object(verb) || verb.id !== request.verbId || !text(verb.version)) throw new TypeError("Verb definition must match the request.");
  return createHash("sha256").update(canonical({ verb, request })).digest("hex");
}

const deny = (code, message) => ({ decision: "deny", reasons: [code], code, message });

/** Host-owned, single-process store for review decisions and one-time consumption. */
export class ApprovalStore {
  #records = new Map();
  #authorizeReviewer;
  #clock;
  #defaultTtlMs;

  constructor({ authorizeReviewer, clock = Date.now, defaultTtlMs = 300_000 }) {
    if (typeof authorizeReviewer !== "function" || typeof clock !== "function" ||
        !Number.isSafeInteger(defaultTtlMs) || defaultTtlMs <= 0) {
      throw new TypeError("Supply reviewer authorization and a positive default TTL.");
    }
    this.#authorizeReviewer = authorizeReviewer;
    this.#clock = clock;
    this.#defaultTtlMs = defaultTtlMs;
  }

  #now() {
    const time = this.#clock();
    if (!Number.isSafeInteger(time) || time < 0) throw new TypeError("Approval clock must return epoch milliseconds.");
    return time;
  }

  #refresh(record) {
    if (["pending", "approved"].includes(record.status) && this.#now() >= record.expiresAt) {
      record.status = "expired";
    }
    return record;
  }

  request({ verb, request, ttlMs = this.#defaultTtlMs }) {
    const reviewed = requestSnapshot(request);
    const definition = snapshot(verb);
    const validation = validateManifest(definition);
    if (!validation.valid || validation.format !== "runtime" || !object(definition) || definition.id !== reviewed.verbId) {
      throw new TypeError("Supply the exact OpenVerb definition for the request.");
    }
    const ajv = new Ajv({ allErrors: true });
    const validate = ajv.compile(definition.inputSchema);
    if (!validate(reviewed.args)) throw new Error("Invalid approval input: " + ajv.errorsText(validate.errors));
    const createdAt = this.#now();
    const expiresAt = createdAt + ttlMs;
    if (!Number.isSafeInteger(ttlMs) || ttlMs <= 0 || !Number.isSafeInteger(expiresAt)) {
      throw new TypeError("Approval TTL must be a positive number of milliseconds.");
    }
    const record = {
      id: randomUUID(), status: "pending", createdAt, expiresAt,
      fingerprint: binding(definition, reviewed), verb: definition, request: reviewed,
      decision: null, consumedAt: null,
    };
    this.#records.set(record.id, record);
    return structuredClone(record);
  }

  get(id) {
    const record = this.#records.get(id);
    return record ? structuredClone(this.#refresh(record)) : null;
  }

  async decide(id, { reviewer, decision, reason = "" }) {
    if (!validActor(reviewer) || reviewer.type !== "user" || !["approve", "deny"].includes(decision) || typeof reason !== "string") {
      throw new TypeError("Supply an authenticated human reviewer, approval decision, and optional reason.");
    }
    const identity = snapshot(reviewer);
    const record = this.#records.get(id);
    if (!record || this.#refresh(record).status !== "pending") throw new Error("Approval is not pending.");
    const authorized = await this.#authorizeReviewer({
      reviewer: structuredClone(identity), approval: structuredClone(record), decision,
    });
    if (authorized !== true) throw new Error("Reviewer is not authorized for this approval.");
    const decidedAt = this.#now();
    // Another reviewer or expiry may have changed the request while authorization was pending.
    if (this.#refresh(record).status !== "pending" || decidedAt >= record.expiresAt) {
      throw new Error("Approval is no longer pending.");
    }
    record.status = decision === "approve" ? "approved" : "denied";
    record.decision = { reviewer: identity, decision, reason, decidedAt };
    return structuredClone(record);
  }

  consume(id, { verb, request }) {
    if (!text(id)) return deny("APPROVAL_REQUIRED", "An exact human approval is required.");
    const record = this.#records.get(id);
    if (!record) return deny("APPROVAL_UNKNOWN", "Approval ID was not found.");
    const reviewed = requestSnapshot(request);
    if (record.fingerprint !== binding(verb, reviewed)) {
      return deny("APPROVAL_MISMATCH", "Approval belongs to a different verb or execution request.");
    }
    this.#refresh(record);
    if (record.status !== "approved") {
      return deny("APPROVAL_" + record.status.toUpperCase(), "Approval is " + record.status + ".");
    }
    const consumedAt = this.#now();
    if (consumedAt >= record.expiresAt) {
      record.status = "expired";
      return deny("APPROVAL_EXPIRED", "Approval is expired.");
    }
    // Synchronous state transition: a concurrent or retried invocation cannot reuse this approval.
    record.status = "consumed";
    record.consumedAt = consumedAt;
    return { decision: "allow", reasons: ["approval_consumed"] };
  }
}

/** Apply human approvals after the existing runtime policy has authorized the request. */
export function createApprovalRuntime({ approvals, requiresApproval, ...config }) {
  if (!(approvals instanceof ApprovalStore) || typeof requiresApproval !== "function" ||
      typeof config.policy !== "function" || !Array.isArray(config.verbs) || !object(config.handlers)) {
    throw new TypeError("Supply the approval store, approval predicate, and host runtime configuration.");
  }
  const verbs = snapshot(config.verbs);
  const manifest = validateManifest(verbs);
  if (!manifest.valid) throw new TypeError("Invalid runtime verb definitions.");
  const index = new Map(verbs.map((verb) => [verb.id, verb]));
  const basePolicy = config.policy;
  const runtimeConfig = { ...config, verbs, handlers: { ...config.handlers } };

  return {
    introspect: () => structuredClone(verbs),
    requestApproval(request, options = {}) {
      const reviewed = requestSnapshot(request);
      const verb = index.get(reviewed.verbId);
      if (!verb) throw new Error("Unknown verb: " + reviewed.verbId);
      return approvals.request({ verb, request: reviewed, ttlMs: options.ttlMs });
    },
    execute(request, { approvalId } = {}) {
      const reviewed = requestSnapshot(request);
      return createRuntime({
        ...runtimeConfig,
        policy: async (verb, actor, context) => {
          const decision = await basePolicy(structuredClone(verb), structuredClone(actor), structuredClone(context));
          if (decision?.decision === "deny") return decision;
          if (decision?.decision !== "allow" || !Array.isArray(decision.reasons)) {
            throw new Error("Invalid decision from the host policy.");
          }
          const required = await requiresApproval({ verb: structuredClone(verb), request: structuredClone(reviewed) });
          if (typeof required !== "boolean") throw new Error("Approval predicate must return a boolean.");
          if (!required) return decision;
          const approval = approvals.consume(approvalId, { verb, request: reviewed });
          if (approval.decision === "deny") return approval;
          return { ...decision, reasons: [...decision.reasons, ...approval.reasons] };
        },
      }).execute(structuredClone(reviewed));
    },
  };
}
