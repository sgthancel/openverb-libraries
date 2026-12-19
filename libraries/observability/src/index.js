import { performance } from "node:perf_hooks";
import { trace, metrics, SpanStatusCode } from "@opentelemetry/api";

const scope = "@openverb/observability";
const version = "0.1.0";
const text = (value) => typeof value === "string" && value.trim() !== "";
const standardEvents = new Set(["policy.allowed", "policy.denied", "handler.error"]);

function outcome(response) {
  if (response?.ok === true && response.denied !== true) return "ok";
  if (response?.ok === false && response.denied === true) return "denied";
  if (response?.ok === false) return "error";
  return "invalid_response";
}

/** Add traces and metrics to an existing OpenVerb runtime without changing execution behavior. */
export function createObservedRuntime({
  runtime,
  tracer,
  meter,
  includeExecutionId = false,
  includeErrorDetails = false,
  onTelemetryError,
}) {
  if (typeof runtime?.execute !== "function" || typeof runtime?.introspect !== "function" ||
      typeof includeExecutionId !== "boolean" || typeof includeErrorDetails !== "boolean" ||
      (onTelemetryError !== undefined && typeof onTelemetryError !== "function")) {
    throw new TypeError("Supply an OpenVerb runtime and valid observability options.");
  }

  function report(error) {
    try {
      if (onTelemetryError) Promise.resolve(onTelemetryError(error)).catch(() => {});
    } catch {
      // Instrumentation failure must never affect an application execution.
    }
  }

  function safe(operation) {
    try {
      return operation();
    } catch (error) {
      report(error);
      return undefined;
    }
  }

  const tracing = safe(() => tracer ?? trace.getTracer(scope, version));
  const measuring = safe(() => meter ?? metrics.getMeter(scope, version));
  const registered = safe(() => {
    const definitions = runtime.introspect();
    return new Map(Array.isArray(definitions)
      ? definitions.filter((verb) => text(verb?.id) && text(verb.version)).map((verb) => [verb.id, verb.version])
      : []);
  }) ?? new Map();
  const count = safe(() => measuring?.createCounter("openverb.execution.count", {
    description: "Completed OpenVerb execution attempts", unit: "1",
  }));
  const duration = safe(() => measuring?.createHistogram("openverb.execution.duration", {
    description: "OpenVerb execution wall-clock duration", unit: "s",
  }));
  const active = safe(() => measuring?.createUpDownCounter("openverb.execution.active", {
    description: "OpenVerb executions currently in flight", unit: "1",
  }));

  function attributes(request) {
    const registeredVersion = registered.get(request?.verbId);
    return {
      "openverb.verb.id": registeredVersion === undefined ? "unknown" : request.verbId,
      "openverb.verb.version": registeredVersion ?? "unknown",
      "openverb.verb.registered": registeredVersion !== undefined,
    };
  }

  async function run(span, request, options, labels) {
    const started = performance.now();
    let status = "exception";
    safe(() => active?.add(1, labels));
    try {
      const response = await runtime.execute(request, ...options);
      status = "invalid_response";
      safe(() => {
        const received = outcome(response);
        const receipt = response?.receipt;
        if (text(receipt?.executionId) && receipt.verbId === request?.verbId && receipt.status === received &&
            (!labels["openverb.verb.registered"] || receipt.verbVersion === labels["openverb.verb.version"])) {
          status = received;
        }
        if (includeExecutionId && text(receipt?.executionId)) span?.setAttribute("openverb.execution.id", receipt.executionId);
        if (Number.isFinite(receipt?.durationMs) && receipt.durationMs >= 0) {
          span?.setAttribute("openverb.receipt.duration_ms", receipt.durationMs);
        }
        if (Array.isArray(response?.events)) {
          for (const event of response.events) {
            if (event?.executionId === receipt?.executionId && standardEvents.has(event?.type)) {
              span?.addEvent("openverb." + event.type);
            }
          }
        }
        if (includeErrorDetails) {
          if (text(response?.error)) span?.setAttribute("openverb.error.message", response.error);
          if (text(response?.reason?.code)) span?.setAttribute("openverb.denial.code", response.reason.code);
          if (text(response?.reason?.message)) span?.setAttribute("openverb.denial.message", response.reason.message);
        }
      });
      return response;
    } catch (error) {
      safe(() => {
        if (includeErrorDetails) span?.recordException(error instanceof Error || typeof error === "string" ? error : String(error));
        else span?.addEvent("openverb.execution.exception");
      });
      throw error;
    } finally {
      const completed = { ...labels, "openverb.execution.status": status };
      const elapsed = Math.max(0, performance.now() - started) / 1000;
      safe(() => count?.add(1, completed));
      safe(() => duration?.record(elapsed, completed));
      safe(() => active?.add(-1, labels));
      safe(() => span?.setAttribute("openverb.execution.status", status));
      if (status === "ok") safe(() => span?.setStatus({ code: SpanStatusCode.OK }));
      else if (status !== "denied") {
        safe(() => span?.setAttribute("error.type", "openverb." + status));
        safe(() => span?.setStatus({ code: SpanStatusCode.ERROR }));
      }
      safe(() => span?.end());
    }
  }

  return {
    introspect: (...args) => runtime.introspect(...args),
    execute(request, ...options) {
      const labels = safe(() => attributes(request)) ?? attributes(null);
      let execution;
      // Even if a custom telemetry provider fails around the callback, execute exactly once.
      const executeOnce = (span) => {
        if (!execution) execution = run(span, request, options, labels);
        return execution;
      };
      try {
        const started = tracing?.startActiveSpan("openverb.execute", { attributes: labels }, executeOnce);
        if (started !== execution && started && typeof started.then === "function") {
          Promise.resolve(started).catch(report);
        }
        return execution ?? executeOnce(null);
      } catch (error) {
        report(error);
        return executeOnce(null);
      }
    },
  };
}
