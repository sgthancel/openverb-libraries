import { randomUUID } from "node:crypto";
import { CronExpressionParser } from "cron-parser";
import { runWorkflow } from "@openverb/workflows";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";
const isRuntime = (runtime) => typeof runtime?.execute === "function" && typeof runtime?.introspect === "function";
const maxEpoch = 8_640_000_000_000_000;

function epoch(value) {
  if (!Number.isSafeInteger(value) || Math.abs(value) > maxEpoch) {
    throw new TypeError("Expected a valid timestamp in epoch milliseconds.");
  }
  return value;
}

function nextCron(timing, id, after) {
  const expression = CronExpressionParser.parse(timing.expression, {
    currentDate: new Date(after), tz: timing.timeZone, hashSeed: id,
  });
  const next = epoch(expression.next().toDate().getTime());
  if (next <= after) throw new Error("Cron expression did not advance.");
  return next;
}

function prepareTiming(timing, id, now) {
  if (!object(timing)) throw new TypeError("Supply a schedule timing.");
  if (timing.type === "once") return { timing: { type: "once", at: epoch(timing.at) }, nextAt: timing.at };
  if (timing.type === "interval") {
    if (!Number.isSafeInteger(timing.everyMs) || timing.everyMs <= 0) {
      throw new TypeError("Interval must be a positive integer number of milliseconds.");
    }
    const startAt = epoch(timing.startAt ?? (now + timing.everyMs));
    return { timing: { type: "interval", everyMs: timing.everyMs, startAt }, nextAt: startAt };
  }
  if (timing.type === "cron") {
    if (!text(timing.expression) || ![5, 6].includes(timing.expression.trim().split(/\s+/).length)) {
      throw new TypeError("Expected a five- or six-field cron expression.");
    }
    const timeZone = timing.timeZone ?? "UTC";
    if (!text(timeZone)) throw new TypeError("Expected an IANA timezone.");
    new Intl.DateTimeFormat("en", { timeZone });
    const startAt = epoch(timing.startAt ?? now);
    const spec = { type: "cron", expression: timing.expression.trim(), timeZone, startAt };
    return { timing: spec, nextAt: nextCron(spec, id, startAt) };
  }
  throw new TypeError("Timing type must be once, interval, or cron.");
}

function following(schedule, scheduledAt, after) {
  const { timing, id } = schedule;
  if (timing.type === "once") return null;
  if (timing.type === "cron") return nextCron(timing, id, after);
  const interval = BigInt(timing.everyMs);
  const skipped = (BigInt(after) - BigInt(scheduledAt)) / interval;
  return epoch(Number(BigInt(scheduledAt) + (skipped + 1n) * interval));
}

/** Host-driven, single-process scheduler for actual OpenVerb workflows. */
export class WorkflowScheduler {
  #jobs = new Map();
  #runtime;
  #resolveExecution;
  #clock;
  #onRun;
  #onError;
  #busy = false;
  #loop = null;

  constructor({ runtime, resolveExecution, clock = Date.now, onRun, onError }) {
    if ((!isRuntime(runtime) && typeof resolveExecution !== "function") ||
        (resolveExecution !== undefined && typeof resolveExecution !== "function") ||
        typeof clock !== "function" || (onRun !== undefined && typeof onRun !== "function") ||
        (onError !== undefined && typeof onError !== "function")) {
      throw new TypeError("Provide a host runtime or runtime resolver and valid scheduler callbacks.");
    }
    this.#runtime = runtime;
    this.#resolveExecution = resolveExecution;
    this.#clock = clock;
    this.#onRun = onRun;
    this.#onError = onError;
  }

  #now() {
    return epoch(this.#clock());
  }

  #notifyError(error) {
    try {
      if (this.#onError) Promise.resolve(this.#onError(error)).catch(() => {});
    } catch {
      // Host error reporting must not retry a completed occurrence.
    }
  }

  schedule({ id, timing, document, inputs = {}, actor, context = {}, availableLibraries = [] }) {
    if (!text(id) || this.#jobs.has(id)) throw new TypeError("Schedule IDs must be nonempty and unique.");
    if (!(text(document) || object(document)) || !object(inputs) || !object(actor) || !text(actor.id) ||
        !["user", "ai", "service", "system"].includes(actor.type) || !object(context) || !Array.isArray(availableLibraries) ||
        !availableLibraries.every(text)) {
      throw new TypeError("Supply a workflow document, inputs, actor, context, and library identifiers.");
    }
    const createdAt = this.#now();
    const prepared = prepareTiming(timing, id, createdAt);
    const schedule = {
      id, ...prepared, createdAt, status: "scheduled", lastRun: null,
      workflow: structuredClone({ document, inputs, actor, context, availableLibraries }),
    };
    this.#jobs.set(id, schedule);
    return structuredClone(schedule);
  }

  get(id) {
    const schedule = this.#jobs.get(id);
    return schedule ? structuredClone(schedule) : null;
  }

  list() {
    return structuredClone([...this.#jobs.values()]);
  }

  cancel(id) {
    const schedule = this.#jobs.get(id);
    if (!schedule || !["scheduled", "running"].includes(schedule.status)) return false;
    schedule.status = "cancelled";
    schedule.nextAt = null;
    return true;
  }

  async #runOne(schedule, now) {
    const scheduledAt = schedule.nextAt;
    const startedAt = Math.max(now, this.#now());
    const run = { id: randomUUID(), scheduleId: schedule.id, scheduledAt, startedAt,
      finishedAt: null, status: "error", report: null, error: null };
    schedule.status = "running";
    schedule.nextAt = null;
    try {
      const execution = this.#resolveExecution
        ? await this.#resolveExecution({ schedule: structuredClone(schedule), occurrence: structuredClone(run) })
        : {};
      if (!object(execution)) throw new TypeError("Runtime resolver must return an execution object.");
      const runtime = execution.runtime ?? this.#runtime;
      if (!isRuntime(runtime)) throw new TypeError("No runtime available for this occurrence.");
      const workflow = structuredClone(schedule.workflow);
      run.report = await runWorkflow({
        ...workflow, runtime,
        actor: execution.actor ?? workflow.actor,
        context: execution.context ?? workflow.context,
      });
      run.status = run.report.status;
    } catch (error) {
      run.error = error instanceof Error ? error.message : String(error);
    }
    try {
      run.finishedAt = Math.max(startedAt, this.#now());
    } catch (error) {
      run.finishedAt = startedAt;
      this.#notifyError(error);
    }

    if (schedule.status !== "cancelled") {
      try {
        schedule.nextAt = following(schedule, scheduledAt, run.finishedAt);
        schedule.status = schedule.nextAt === null ? "completed" : "scheduled";
      } catch (error) {
        schedule.status = "failed";
        schedule.scheduleError = error instanceof Error ? error.message : String(error);
        this.#notifyError(error);
      }
    }
    schedule.lastRun = structuredClone(run);
    try {
      await this.#onRun?.(structuredClone(run));
    } catch (error) {
      this.#notifyError(error);
    }
    return run;
  }

  /** Dispatch at most one outstanding occurrence per due schedule, in due-time order. */
  async runDue(now = this.#now()) {
    epoch(now);
    if (this.#busy) throw new Error("A scheduler tick is already running.");
    this.#busy = true;
    const runs = [];
    try {
      const due = [...this.#jobs.values()]
        .filter((schedule) => schedule.status === "scheduled" && schedule.nextAt <= now)
        .sort((a, b) => a.nextAt - b.nextAt);
      for (const schedule of due) {
        if (schedule.status === "scheduled") runs.push(await this.#runOne(schedule, now));
      }
      return structuredClone(runs);
    } finally {
      this.#busy = false;
    }
  }

  /** Start polling while the host process remains running. */
  start({ pollMs = 1000 } = {}) {
    if (!Number.isInteger(pollMs) || pollMs < 1 || pollMs > 2_147_483_647) {
      throw new TypeError("Polling must use a valid positive Node timer interval.");
    }
    if (this.#loop) throw new Error("Scheduler polling is already running.");
    const loop = { timer: null };
    this.#loop = loop;
    const tick = async () => {
      if (this.#loop !== loop) return;
      try {
        if (!this.#busy) await this.runDue();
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
}
