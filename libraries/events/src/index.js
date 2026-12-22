import { randomUUID } from "node:crypto";

const text = (value) => typeof value === "string" && value.trim() !== "";
const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const statuses = new Set(["ok", "denied", "error"]);
const receiptFields = ["executionId", "verbId", "verbVersion", "actorId", "tenantId", "timestamp", "status", "durationMs"];

function timestamp(value) {
  return typeof value === "string" && Number.isFinite(Date.parse(value)) && new Date(value).toISOString() === value;
}

function executionSnapshot(response) {
  const receipt = response?.receipt;
  if (!object(receipt) || !receiptFields.slice(0, 5).every((field) => text(receipt[field])) ||
      !timestamp(receipt.timestamp) || !statuses.has(receipt.status) ||
      !Number.isSafeInteger(receipt.durationMs) || receipt.durationMs < 0 || !Array.isArray(response.events)) {
    throw new TypeError("Expected a complete OpenVerb receipt and event array.");
  }
  const expectedStatus = response.ok === true && response.denied !== true ? "ok"
    : response.ok === false ? (response.denied === true ? "denied" : "error") : null;
  if (expectedStatus !== receipt.status) throw new TypeError("Execution outcome does not match its receipt.");
  const events = response.events.map((event) => {
    if (!object(event) || !text(event.type) || event.executionId !== receipt.executionId ||
        !timestamp(event.timestamp) || !object(event.data)) {
      throw new TypeError("Expected an event belonging to the execution receipt.");
    }
    return structuredClone({ type: event.type, timestamp: event.timestamp, executionId: event.executionId, data: event.data });
  });
  return { receipt: Object.fromEntries(receiptFields.map((field) => [field, receipt[field]])), events };
}

function pattern(value) {
  return text(value) && (value === "*" || !value.includes("*") ||
    (value.endsWith(".*") && value.length > 2 && !value.slice(0, -2).includes("*")));
}

function matches(subscription, event, receipt) {
  return (subscription.tenantId === undefined || subscription.tenantId === receipt.tenantId) &&
    (subscription.verbId === undefined || subscription.verbId === receipt.verbId) &&
    (subscription.status === undefined || subscription.status === receipt.status) &&
    subscription.types.some((type) => type === "*" || type === event.type ||
      (type.endsWith(".*") && event.type.startsWith(type.slice(0, -1))));
}

/** In-process publisher for completed OpenVerb executions. */
export class EventBus {
  #subscriptions = new Map();

  subscribe({ types, tenantId, verbId, status, includeData = false }, handler) {
    if (!Array.isArray(types) || !types.length || !types.every(pattern) ||
        (tenantId !== undefined && !text(tenantId)) ||
        (verbId !== undefined && !text(verbId)) ||
        (status !== undefined && !statuses.has(status)) ||
        typeof includeData !== "boolean" || typeof handler !== "function") {
      throw new TypeError("Supply event type patterns, valid optional filters, and a subscriber.");
    }
    const id = randomUUID();
    this.#subscriptions.set(id, { id, types: [...new Set(types)], tenantId, verbId, status, includeData, handler });
    return { id, unsubscribe: () => this.#subscriptions.delete(id) };
  }

  /** Deliver events in execution order, isolating subscriber data and failures. */
  async publishExecution(response) {
    const { receipt, events } = executionSnapshot(response);
    const subscriptions = [...this.#subscriptions.values()];
    const failures = [];
    let delivered = 0;
    for (const event of events) {
      const selected = subscriptions.filter((subscription) => matches(subscription, event, receipt));
      const results = await Promise.allSettled(selected.map(async (subscription) => {
        const outgoing = { type: event.type, timestamp: event.timestamp, executionId: event.executionId };
        if (subscription.includeData) outgoing.data = structuredClone(event.data);
        await subscription.handler({ event: outgoing, receipt: { ...receipt } });
      }));
      for (const [index, result] of results.entries()) {
        if (result.status === "fulfilled") delivered++;
        else failures.push({ subscriptionId: selected[index].id, eventType: event.type, executionId: event.executionId });
      }
    }
    return { executionId: receipt.executionId, eventCount: events.length, delivered, failures };
  }
}

/** Forward completed execution events without replacing runtime results or receipts. */
export function createEventRuntime({ runtimeFactory, bus, onDispatch }) {
  if (!(bus instanceof EventBus) || typeof runtimeFactory !== "function" ||
      (onDispatch !== undefined && typeof onDispatch !== "function")) {
    throw new TypeError("Provide an OpenVerb runtime factory, EventBus, and optional dispatch observer.");
  }
  function newRuntime() {
    const runtime = runtimeFactory();
    if (typeof runtime?.execute !== "function" || typeof runtime?.introspect !== "function") {
      throw new TypeError("Runtime factory must return an OpenVerb runtime.");
    }
    return runtime;
  }
  return {
    introspect: (...args) => newRuntime().introspect(...args),
    async execute(request, ...options) {
      const response = await newRuntime().execute(request, ...options);
      let report;
      try {
        report = await bus.publishExecution(response);
      } catch {
        report = { executionId: null, eventCount: 0, delivered: 0, failures: [], error: "INVALID_EXECUTION_EVENTS" };
      }
      if (onDispatch) {
        try {
          await onDispatch(report);
        } catch {
          // Notification or reporting failures must not alter the runtime's outcome.
        }
      }
      return response;
    },
  };
}
