import { randomUUID } from "node:crypto";
import { DatabaseSync } from "node:sqlite";
import { runWorkflow } from "@openverb/workflows";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";
const isRuntime = (runtime) => typeof runtime?.execute === "function" && typeof runtime?.introspect === "function";
const statuses = ["queued", "running", "succeeded", "denied", "blocked", "failed", "cancelled", "interrupted"];
const outcomes = { ok: "succeeded", denied: "denied", blocked: "blocked", error: "failed" };

function timestamp(value) {
  if (!Number.isSafeInteger(value) || value < 0 || value > 8_640_000_000_000_000) {
    throw new TypeError("Expected a valid epoch-millisecond timestamp.");
  }
  return value;
}

function assertJson(value, ancestors = new Set()) {
  if (value === null || typeof value === "string" || typeof value === "boolean" || Number.isFinite(value)) return;
  if (typeof value !== "object" || ancestors.has(value) || Object.getOwnPropertySymbols(value).length ||
      (!Array.isArray(value) && ![Object.prototype, null].includes(Object.getPrototypeOf(value)))) {
    throw new TypeError("Job data must be acyclic JSON values.");
  }
  if (Array.isArray(value)) {
    const keys = Object.keys(value);
    if (keys.length !== value.length || keys.some((key, index) => key !== String(index))) {
      throw new TypeError("Job arrays must contain dense JSON values.");
    }
  }
  ancestors.add(value);
  for (const item of Object.values(value)) assertJson(item, ancestors);
  ancestors.delete(value);
}

function encode(value) {
  assertJson(value);
  return JSON.stringify(value);
}

function decode(row) {
  if (!row) return null;
  const { workflowJson, reportJson, ...metadata } = row;
  return { ...metadata, workflow: JSON.parse(workflowJson), report: reportJson === null ? null : JSON.parse(reportJson) };
}

/** Durable, host-managed OpenVerb workflow queue backed by local SQLite. */
export class WorkflowJobQueue {
  #db;
  #workerId = randomUUID();
  #runtime;
  #resolveExecution;
  #concurrency;
  #clock;
  #onJob;
  #onError;
  #busy = false;
  #loop = null;

  constructor({ path, runtime, resolveExecution, concurrency = 1, clock = Date.now, onJob, onError }) {
    if (!text(path) || (!isRuntime(runtime) && typeof resolveExecution !== "function") ||
        (resolveExecution !== undefined && typeof resolveExecution !== "function") ||
        !Number.isSafeInteger(concurrency) || concurrency <= 0 || typeof clock !== "function" ||
        (onJob !== undefined && typeof onJob !== "function") || (onError !== undefined && typeof onError !== "function")) {
      throw new TypeError("Supply a database path, runtime or resolver, and positive worker concurrency.");
    }
    this.#runtime = runtime;
    this.#resolveExecution = resolveExecution;
    this.#concurrency = concurrency;
    this.#clock = clock;
    this.#onJob = onJob;
    this.#onError = onError;
    const db = new DatabaseSync(path);
    try {
      db.exec(`
        PRAGMA busy_timeout = 5000;
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS openverb_jobs (
          id TEXT PRIMARY KEY NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','denied','blocked','failed','cancelled','interrupted')),
          priority INTEGER NOT NULL,
          createdAt INTEGER NOT NULL,
          notBefore INTEGER NOT NULL,
          startedAt INTEGER,
          finishedAt INTEGER,
          workerId TEXT,
          workflowJson TEXT NOT NULL,
          reportJson TEXT,
          error TEXT
        ) STRICT;
        CREATE INDEX IF NOT EXISTS openverb_jobs_due ON openverb_jobs(status, priority DESC, notBefore, createdAt, id);
      `);
      this.#db = db;
    } catch (error) {
      db.close();
      throw error;
    }
  }

  get workerId() {
    return this.#workerId;
  }

  #database() {
    if (!this.#db) throw new Error("Job queue is closed.");
    return this.#db;
  }

  #now() {
    return timestamp(this.#clock());
  }

  #notifyError(error) {
    try {
      if (this.#onError) Promise.resolve(this.#onError(error)).catch(() => {});
    } catch {
      // Reporting failures cannot cause an executed job to be retried.
    }
  }

  enqueue({ id = randomUUID(), document, inputs = {}, actor, context = {}, availableLibraries = [], priority = 0, notBefore }) {
    if (!text(id) || !(text(document) || object(document)) || !object(inputs) || !object(actor) ||
        !text(actor.id) || !["user", "ai", "service", "system"].includes(actor.type) || !object(context) ||
        !Array.isArray(availableLibraries) || !availableLibraries.every(text) || !Number.isSafeInteger(priority)) {
      throw new TypeError("Supply a job ID, workflow, host actor, and valid queue metadata.");
    }
    const now = this.#now();
    const workflow = encode({ document, inputs, actor, context, availableLibraries });
    const row = this.#database().prepare(`
      INSERT INTO openverb_jobs(id,status,priority,createdAt,notBefore,workflowJson)
      VALUES (?, 'queued', ?, ?, ?, ?) RETURNING *
    `).get(id, priority, now, timestamp(notBefore ?? now), workflow);
    return decode(row);
  }

  get(id) {
    return decode(this.#database().prepare("SELECT * FROM openverb_jobs WHERE id = ?").get(id));
  }

  list({ status = null, limit = 100 } = {}) {
    if ((status !== null && !statuses.includes(status)) || !Number.isInteger(limit) || limit < 1 || limit > 1000) {
      throw new TypeError("Expected a valid job status and limit between 1 and 1000.");
    }
    return this.#database().prepare(`
      SELECT * FROM openverb_jobs WHERE (? IS NULL OR status = ?)
      ORDER BY createdAt DESC, id LIMIT ?
    `).all(status, status, limit).map(decode);
  }

  cancel(id) {
    const result = this.#database().prepare(`
      UPDATE openverb_jobs SET status='cancelled', finishedAt=? WHERE id=? AND status='queued'
    `).run(this.#now(), id);
    return result.changes === 1;
  }

  /** Host must first establish that the claimed worker will not resume execution. */
  markInterrupted(id, workerId) {
    if (!text(workerId)) throw new TypeError("Supply the abandoned worker ID.");
    if (workerId === this.#workerId && this.#busy) throw new Error("Cannot interrupt jobs owned by an active local worker.");
    const result = this.#database().prepare(`
      UPDATE openverb_jobs SET status='interrupted', finishedAt=?, error='Worker interrupted; execution outcome unknown.'
      WHERE id=? AND workerId=? AND status='running'
    `).run(this.#now(), id, workerId);
    return result.changes === 1;
  }

  #claim() {
    const now = this.#now();
    return decode(this.#database().prepare(`
      UPDATE openverb_jobs SET status='running', workerId=?, startedAt=?
      WHERE id = (
        SELECT id FROM openverb_jobs WHERE status='queued' AND notBefore<=?
        ORDER BY priority DESC, notBefore, createdAt, id LIMIT 1
      ) AND status='queued'
      RETURNING *
    `).get(this.#workerId, now, now));
  }

  async #run(job) {
    let report = null;
    let error = null;
    let status = "failed";
    try {
      const execution = this.#resolveExecution ? await this.#resolveExecution(structuredClone(job)) : {};
      if (!object(execution)) throw new TypeError("Runtime resolver must return an execution object.");
      const runtime = execution.runtime ?? this.#runtime;
      if (!isRuntime(runtime)) throw new TypeError("No runtime available for this job.");
      report = await runWorkflow({ ...job.workflow, runtime,
        actor: execution.actor ?? job.workflow.actor, context: execution.context ?? job.workflow.context });
      status = outcomes[report.status] ?? "failed";
    } catch (failure) {
      error = failure instanceof Error ? failure.message : String(failure);
    }
    let finishedAt = job.startedAt;
    try {
      finishedAt = Math.max(finishedAt, this.#now());
    } catch (failure) {
      this.#notifyError(failure);
    }

    let completed;
    try {
      const row = this.#database().prepare(`
        UPDATE openverb_jobs SET status=?, finishedAt=?, reportJson=?, error=?
        WHERE id=? AND workerId=? AND status='running' RETURNING *
      `).get(status, finishedAt, report === null ? null : encode(report), error, job.id, this.#workerId);
      if (!row) throw new Error("Job claim changed before completion.");
      completed = { job: decode(row), stored: true };
    } catch (failure) {
      this.#notifyError(failure);
      completed = { job: { ...job, status, finishedAt, report, error }, stored: false };
    }
    try {
      await this.#onJob?.(structuredClone(completed));
    } catch (failure) {
      this.#notifyError(failure);
    }
    return completed;
  }

  /** Claim and run at most limit jobs with a bounded number of concurrent workflows. */
  async drain({ limit = 100 } = {}) {
    this.#database();
    if (!Number.isSafeInteger(limit) || limit <= 0) throw new TypeError("Drain limit must be positive.");
    if (this.#busy) throw new Error("A local queue drain is already running.");
    this.#busy = true;
    const results = [];
    let claimed = 0;
    try {
      const worker = async () => {
        while (claimed < limit) {
          const job = this.#claim();
          if (!job) return;
          const index = claimed++;
          results[index] = await this.#run(job);
        }
      };
      const workers = await Promise.allSettled(Array.from({ length: Math.min(limit, this.#concurrency) }, worker));
      const failure = workers.find((result) => result.status === "rejected");
      if (failure) throw failure.reason;
      return structuredClone(results);
    } finally {
      this.#busy = false;
    }
  }

  start({ pollMs = 1000, limit = 100 } = {}) {
    this.#database();
    if (!Number.isInteger(pollMs) || pollMs < 1 || pollMs > 2_147_483_647 || !Number.isSafeInteger(limit) || limit <= 0) {
      throw new TypeError("Supply a positive poll interval and drain limit.");
    }
    if (this.#loop) throw new Error("Queue polling is already running.");
    const loop = { timer: null };
    this.#loop = loop;
    const tick = async () => {
      if (this.#loop !== loop) return;
      try {
        if (!this.#busy) await this.drain({ limit });
      } catch (error) {
        this.#notifyError(error);
      }
      if (this.#loop === loop) loop.timer = setTimeout(tick, pollMs);
    };
    loop.timer = setTimeout(tick, 0);
  }

  stop() {
    if (!this.#loop) return false;
    clearTimeout(this.#loop.timer);
    this.#loop = null;
    return true;
  }

  close() {
    if (this.#loop || this.#busy) throw new Error("Stop polling and wait for active jobs before closing.");
    if (!this.#db) return;
    this.#db.close();
    this.#db = null;
  }
}
