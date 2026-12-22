import { createHash } from "node:crypto";
import { DatabaseSync } from "node:sqlite";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";

function canonical(value, ancestors = new Set(), omitUndefined = false) {
  if (value === null || typeof value === "string" || typeof value === "boolean") return JSON.stringify(value);
  if (typeof value === "number" && Number.isFinite(value)) return Object.is(value, -0) ? "-0" : JSON.stringify(value);
  if (typeof value !== "object" || ancestors.has(value) || Object.getOwnPropertySymbols(value).length ||
      (!Array.isArray(value) && ![Object.prototype, null].includes(Object.getPrototypeOf(value)))) {
    throw new TypeError("Idempotency data must contain acyclic JSON values.");
  }
  ancestors.add(value);
  let result;
  if (Array.isArray(value)) {
    const keys = Object.keys(value);
    if (keys.length !== value.length || keys.some((key, index) => key !== String(index))) {
      throw new TypeError("Idempotency arrays must contain dense JSON values.");
    }
    result = "[" + value.map((item) => canonical(item, ancestors, omitUndefined)).join(",") + "]";
  } else {
    const keys = Object.keys(value).filter((key) => !omitUndefined || value[key] !== undefined).sort();
    result = "{" + keys.map((key) => JSON.stringify(key) + ":" + canonical(value[key], ancestors, omitUndefined)).join(",") + "}";
  }
  ancestors.delete(value);
  return result;
}

const digest = (value) => createHash("sha256").update(value).digest("hex");

function snapshot(value, omitUndefined = false) {
  return JSON.parse(canonical(value, new Set(), omitUndefined));
}

/** Durable execution claims shared by runtimes using the same local SQLite database. */
export class IdempotencyStore {
  #db;
  #claim;
  #lookup;
  #finish;
  #active = 0;

  constructor(path) {
    if (!text(path)) throw new TypeError("Supply a host-selected SQLite database path.");
    const database = new DatabaseSync(path);
    try {
      database.exec(`
        PRAGMA busy_timeout = 5000;
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS openverb_idempotency (
          scopeKey TEXT PRIMARY KEY NOT NULL,
          fingerprint TEXT NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('in_progress', 'completed', 'uncertain')),
          responseJson TEXT,
          CHECK ((status = 'completed' AND responseJson IS NOT NULL) OR
                 (status <> 'completed' AND responseJson IS NULL))
        ) STRICT;
      `);
      this.#claim = database.prepare(`
        INSERT INTO openverb_idempotency (scopeKey, fingerprint, status)
        VALUES (?, ?, 'in_progress') ON CONFLICT (scopeKey) DO NOTHING
      `);
      this.#lookup = database.prepare("SELECT fingerprint, status, responseJson FROM openverb_idempotency WHERE scopeKey = ?");
      this.#finish = database.prepare(`
        UPDATE openverb_idempotency SET status = ?, responseJson = ?
        WHERE scopeKey = ? AND fingerprint = ? AND status = 'in_progress'
      `);
      this.#db = database;
    } catch (error) {
      database.close();
      throw error;
    }
  }

  async execute({ key, verb, request, authorize, run }) {
    if (!text(key) || key.length > 256 || !object(verb) || !text(verb.id) || !text(verb.version) ||
        !object(request) || request.verbId !== verb.id || !Object.hasOwn(request, "args") ||
        !object(request.actor) || !text(request.actor.id) ||
        !["user", "ai", "service", "system"].includes(request.actor.type) ||
        !object(request.context) ||
        (request.context.tenantId !== undefined && !text(request.context.tenantId)) ||
        typeof authorize !== "function" || typeof run !== "function") {
      throw new TypeError("Supply an exact verb, execution request, scoped key, host authorization, and executor.");
    }
    const definition = snapshot(verb);
    const reviewed = snapshot(request);
    const scopeKey = digest(canonical([reviewed.context.tenantId ?? null, reviewed.actor.type, reviewed.actor.id, key]));
    const fingerprint = digest(canonical({ verb: definition, request: reviewed }));

    this.#active++;
    try {
      // Every call, including a replay, must pass current host authorization.
      if (await authorize({ verb: structuredClone(definition), request: structuredClone(reviewed) }) !== true) {
        return { status: "unauthorized" };
      }
      const claim = this.#claim.run(scopeKey, fingerprint);
      if (claim.changes === 0) {
        const existing = this.#lookup.get(scopeKey);
        if (existing.fingerprint !== fingerprint) return { status: "conflict" };
        if (existing.status !== "completed") return { status: existing.status };
        return { status: "completed", replayed: true, response: JSON.parse(existing.responseJson) };
      }

      let responseJson;
      try {
        const response = await run(structuredClone(reviewed));
        if (!object(response) || typeof response.ok !== "boolean") throw new TypeError("Expected a runtime response.");
        responseJson = canonical(response, new Set(), true);
      } catch {
        this.#finish.run("uncertain", null, scopeKey, fingerprint);
        return { status: "uncertain" };
      }
      // A failure to persist leaves the claim in progress; retrying must never execute it again.
      const update = this.#finish.run("completed", responseJson, scopeKey, fingerprint);
      if (update.changes !== 1) throw new Error("Execution completed but its idempotency record was not updated.");
      return { status: "completed", replayed: false, response: JSON.parse(responseJson) };
    } finally {
      this.#active--;
    }
  }

  close() {
    if (this.#active !== 0) throw new Error("Wait for active executions before closing the store.");
    this.#db.close();
  }
}

/** Wrap a runtime's keyed requests while preserving its original responses and receipts. */
export function createIdempotentRuntime({ runtime, store, authorize }) {
  if (!(store instanceof IdempotencyStore) || typeof runtime?.execute !== "function" ||
      typeof runtime?.introspect !== "function" || typeof authorize !== "function") {
    throw new TypeError("Provide a runtime, IdempotencyStore, and current authorization callback.");
  }
  return {
    introspect: () => runtime.introspect(),
    async execute(request, { key } = {}) {
      const reviewed = snapshot(request);
      const definitions = await runtime.introspect();
      if (!Array.isArray(definitions)) throw new TypeError("Expected runtime verb definitions.");
      const matches = definitions.filter((verb) => verb.id === reviewed?.verbId);
      if (matches.length !== 1) throw new Error("Expected exactly one matching verb definition.");
      return store.execute({ key, verb: matches[0], request: reviewed, authorize,
        run: (execution) => runtime.execute(execution) });
    },
  };
}
