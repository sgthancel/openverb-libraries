import { DatabaseSync } from "node:sqlite";

const fields = ["executionId", "verbId", "verbVersion", "timestamp", "actorId", "tenantId", "status", "durationMs"];
const statuses = new Set(["ok", "denied", "error"]);

function nonempty(value, field) {
  if (typeof value !== "string" || !value.trim()) throw new TypeError("Expected nonempty " + field + ".");
}

function checkStatus(status) {
  if (!statuses.has(status)) throw new TypeError("Expected status ok, denied, or error.");
}

export class ReceiptStore {
  #database;
  #insert;
  #get;
  #list;

  constructor(path) {
    nonempty(path, "database path");
    const database = new DatabaseSync(path);
    this.#database = database;
    try {
      database.exec(`
        PRAGMA busy_timeout = 5000;
        CREATE TABLE IF NOT EXISTS openverb_receipts (
          executionId TEXT PRIMARY KEY NOT NULL,
          verbId TEXT NOT NULL,
          verbVersion TEXT NOT NULL,
          timestamp TEXT NOT NULL,
          actorId TEXT NOT NULL,
          tenantId TEXT NOT NULL,
          status TEXT NOT NULL CHECK (status IN ('ok', 'denied', 'error')),
          durationMs INTEGER NOT NULL CHECK (durationMs >= 0)
        ) STRICT;
        CREATE INDEX IF NOT EXISTS openverb_receipts_recent
          ON openverb_receipts (timestamp DESC, executionId DESC);
      `);
      this.#insert = database.prepare(`
        INSERT INTO openverb_receipts (${fields.join(", ")})
        VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (executionId) DO NOTHING
      `);
      this.#get = database.prepare("SELECT * FROM openverb_receipts WHERE executionId = ?");
      this.#list = database.prepare(`
        SELECT * FROM openverb_receipts
        WHERE (? IS NULL OR tenantId = ?) AND (? IS NULL OR verbId = ?) AND (? IS NULL OR status = ?)
        ORDER BY timestamp DESC, executionId DESC LIMIT ?
      `);
    } catch (error) {
      database.close();
      throw error;
    }
  }

  record(receipt) {
    if (!receipt || typeof receipt !== "object") throw new TypeError("Expected an OpenVerb receipt.");
    const entry = Object.fromEntries(fields.map((field) => [field, receipt[field]]));
    for (const field of fields.slice(0, 6)) nonempty(entry[field], field);
    const time = new Date(entry.timestamp);
    if (!Number.isFinite(time.getTime()) || time.toISOString() !== entry.timestamp) {
      throw new TypeError("Expected a UTC ISO timestamp with milliseconds.");
    }
    checkStatus(entry.status);
    if (!Number.isSafeInteger(entry.durationMs) || entry.durationMs < 0) {
      throw new TypeError("Expected a nonnegative integer durationMs.");
    }

    const { changes } = this.#insert.run(...fields.map((field) => entry[field]));
    if (changes === 0) {
      const existing = this.#get.get(entry.executionId);
      if (fields.some((field) => existing[field] !== entry[field])) {
        throw new Error("A different receipt already exists for this execution ID.");
      }
    }
    return entry;
  }

  get(executionId) {
    nonempty(executionId, "execution ID");
    const receipt = this.#get.get(executionId);
    return receipt ? { ...receipt } : null;
  }

  list({ tenantId = null, verbId = null, status = null, limit = 50 } = {}) {
    if (tenantId !== null) nonempty(tenantId, "tenant ID");
    if (verbId !== null) nonempty(verbId, "verb ID");
    if (status !== null) checkStatus(status);
    if (!Number.isInteger(limit) || limit < 1 || limit > 1000) {
      throw new RangeError("Expected a limit between 1 and 1000.");
    }
    return this.#list.all(tenantId, tenantId, verbId, verbId, status, status, limit)
      .map((row) => ({ ...row }));
  }

  close() {
    if (this.#database) {
      this.#database.close();
      this.#database = null;
    }
  }
}
