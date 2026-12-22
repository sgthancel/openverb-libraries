import { createHash, randomUUID } from "node:crypto";
import { DatabaseSync } from "node:sqlite";
import { runWorkflow } from "@openverb/workflows";

const text = (value) => typeof value === "string" && value.trim() !== "";
const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

function canonical(value, parents = new Set(), omitUndefined = false) {
  if (value === null || typeof value === "boolean" || typeof value === "string") return JSON.stringify(value);
  if (typeof value === "number" && Number.isFinite(value)) return Object.is(value, -0) ? "-0" : JSON.stringify(value);
  if (typeof value !== "object" || parents.has(value) || Object.getOwnPropertySymbols(value).length ||
      (!Array.isArray(value) && ![Object.prototype, null].includes(Object.getPrototypeOf(value)))) {
    throw new TypeError("Checkpoint data must contain acyclic JSON values.");
  }
  parents.add(value);
  let serialized;
  if (Array.isArray(value)) {
    const keys = Object.keys(value);
    if (keys.length !== value.length || keys.some((key, index) => key !== String(index))) {
      throw new TypeError("Checkpoint arrays must contain dense JSON values.");
    }
    serialized = "[" + value.map((item) => canonical(item, parents, omitUndefined)).join(",") + "]";
  } else {
    const keys = Object.keys(value).filter((key) => !omitUndefined || value[key] !== undefined).sort();
    serialized = "{" + keys.map((key) => JSON.stringify(key) + ":" + canonical(value[key], parents, omitUndefined)).join(",") + "}";
  }
  parents.delete(value);
  return serialized;
}

const snapshot = (value) => JSON.parse(canonical(value));
const fingerprint = (value) => createHash("sha256").update(canonical(value)).digest("hex");

/** Local SQLite execution journal for the published sequential workflow runner. */
export class CheckpointStore {
  #db;
  #active = 0;

  constructor(path) {
    if (!text(path)) throw new TypeError("Supply a host-selected SQLite path.");
    const db = new DatabaseSync(path);
    try {
      db.exec(`
        PRAGMA busy_timeout = 5000;
        PRAGMA journal_mode = WAL;
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS openverb_checkpoints (
          id TEXT PRIMARY KEY NOT NULL,
          fingerprint TEXT NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('idle','running','finished','uncertain')),
          owner TEXT,
          reportJson TEXT
        ) STRICT;
        CREATE TABLE IF NOT EXISTS openverb_checkpoint_actions (
          runId TEXT NOT NULL REFERENCES openverb_checkpoints(id),
          sequence INTEGER NOT NULL,
          fingerprint TEXT NOT NULL,
          responseJson TEXT,
          PRIMARY KEY(runId, sequence)
        ) STRICT;
      `);
      this.#db = db;
    } catch (error) {
      db.close();
      throw error;
    }
  }

  #transaction(operation) {
    this.#db.exec("BEGIN IMMEDIATE");
    try {
      const result = operation();
      this.#db.exec("COMMIT");
      return result;
    } catch (error) {
      this.#db.exec("ROLLBACK");
      throw error;
    }
  }

  #run(id) {
    return this.#db.prepare("SELECT * FROM openverb_checkpoints WHERE id = ?").get(id);
  }

  #pending(id) {
    return this.#db.prepare("SELECT sequence FROM openverb_checkpoint_actions WHERE runId = ? AND responseJson IS NULL").get(id);
  }

  #completed(id) {
    return this.#db.prepare("SELECT COUNT(*) AS count FROM openverb_checkpoint_actions WHERE runId = ? AND responseJson IS NOT NULL").get(id).count;
  }

  #owns(id, owner) {
    const run = this.#run(id);
    if (run?.status !== "running" || run.owner !== owner) throw new Error("Checkpoint ownership was lost.");
  }

  #claim(id, hash, owner) {
    return this.#transaction(() => {
      const run = this.#run(id);
      if (!run) {
        this.#db.prepare("INSERT INTO openverb_checkpoints(id,fingerprint,status,owner) VALUES (?,?,'running',?)").run(id, hash, owner);
        return null;
      }
      if (run.fingerprint !== hash) return { status: "conflict" };
      if (run.status === "finished") return { status: "finished", report: JSON.parse(run.reportJson) };
      if (run.status === "running") return { status: "in_progress" };
      if (run.status === "uncertain") return { status: "uncertain" };
      if (this.#pending(id)) {
        this.#db.prepare("UPDATE openverb_checkpoints SET status='uncertain',owner=NULL WHERE id=?").run(id);
        return { status: "uncertain" };
      }
      this.#db.prepare("UPDATE openverb_checkpoints SET status='running',owner=? WHERE id=?").run(owner, id);
      return null;
    });
  }

  #finish(id, owner, status, reportJson = null) {
    const update = this.#db.prepare(`
      UPDATE openverb_checkpoints SET status=?,owner=NULL,reportJson=?
      WHERE id=? AND owner=? AND status='running'
    `).run(status, reportJson, id, owner);
    if (update.changes !== 1) throw new Error("Checkpoint ownership was lost.");
  }

  /** Resume only after the host establishes the previous owner cannot continue. */
  recoverInterrupted(id) {
    if (!text(id)) throw new TypeError("Supply a workflow checkpoint ID.");
    return this.#transaction(() => {
      const run = this.#run(id);
      if (run?.status !== "running") throw new Error("Checkpoint is not running.");
      const status = this.#pending(id) ? "uncertain" : "idle";
      this.#finish(id, run.owner, status);
      return { status, completedActions: this.#completed(id) };
    });
  }

  async run({ id, document, runtime, actor, context = {}, inputs = {}, availableLibraries = [],
    authorize, maxNewActions = Infinity }) {
    if (!text(id) || id.length > 256 || typeof runtime?.execute !== "function" ||
        typeof runtime?.introspect !== "function" || typeof authorize !== "function" ||
        !object(actor) || !text(actor.id) || !object(context) ||
        (maxNewActions !== Infinity && (!Number.isSafeInteger(maxNewActions) || maxNewActions < 0))) {
      throw new TypeError("Supply a checkpoint ID, runtime, actor, host authorization, and optional action budget.");
    }
    const workflow = snapshot({ document, actor, context, inputs, availableLibraries });
    this.#active++;
    try {
      const definitions = snapshot(await runtime.introspect());
      if (!Array.isArray(definitions)) throw new TypeError("Expected runtime verb definitions.");
      if (await authorize(structuredClone(workflow)) !== true) return { status: "unauthorized" };
      const hash = fingerprint({ workflow, definitions });
      const owner = randomUUID();
      const existing = this.#claim(id, hash, owner);
      if (existing) return existing;

      let sequence = 0;
      let newActions = 0;
      let paused = false;
      let uncertain = false;
      let failure;
      const replayRuntime = {
        introspect: () => structuredClone(definitions),
        execute: async (request) => {
          const index = sequence++;
          const requestHash = fingerprint(request);
          let recorded;
          try {
            recorded = this.#transaction(() => {
              this.#owns(id, owner);
              const prior = this.#db.prepare("SELECT fingerprint,responseJson FROM openverb_checkpoint_actions WHERE runId=? AND sequence=?").get(id, index);
              if (prior) {
                if (prior.fingerprint !== requestHash || prior.responseJson === null) throw new Error("Checkpoint action has changed or is unresolved.");
                return prior;
              }
              if (newActions >= maxNewActions) {
                paused = true;
                return null;
              }
              this.#db.prepare("INSERT INTO openverb_checkpoint_actions(runId,sequence,fingerprint) VALUES (?,?,?)").run(id, index, requestHash);
              return null;
            });
          } catch (error) {
            failure = error;
            throw error;
          }
          if (recorded) return JSON.parse(recorded.responseJson);
          if (paused) throw new Error("Workflow action budget reached.");
          newActions++;
          try {
            const response = await runtime.execute(structuredClone(request));
            const encoded = canonical(response, new Set(), true);
            this.#transaction(() => {
              this.#owns(id, owner);
              const update = this.#db.prepare("UPDATE openverb_checkpoint_actions SET responseJson=? WHERE runId=? AND sequence=? AND responseJson IS NULL").run(encoded, id, index);
              if (update.changes !== 1) throw new Error("Checkpoint action recording failed.");
            });
            return JSON.parse(encoded);
          } catch (error) {
            uncertain = true;
            throw error;
          }
        },
      };

      let report;
      try {
        report = await runWorkflow({ ...workflow, runtime: replayRuntime });
      } catch (error) {
        this.#finish(id, owner, this.#pending(id) ? "uncertain" : "idle");
        throw error;
      }
      if (uncertain || this.#pending(id)) {
        this.#finish(id, owner, "uncertain");
        return { status: "uncertain", completedActions: this.#completed(id) };
      }
      if (failure) {
        this.#finish(id, owner, "idle");
        throw failure;
      }
      if (paused) {
        this.#finish(id, owner, "idle");
        return { status: "paused", completedActions: this.#completed(id) };
      }
      const completedActions = this.#completed(id);
      if (sequence < completedActions) {
        this.#finish(id, owner, "uncertain");
        return { status: "uncertain", completedActions };
      }
      this.#finish(id, owner, "finished", canonical(report, new Set(), true));
      return { status: "finished", report };
    } finally {
      this.#active--;
    }
  }

  close() {
    if (this.#active) throw new Error("Wait for active checkpoint executions before closing.");
    this.#db.close();
  }
}
