import assert from "node:assert/strict";
import { context, metrics, trace, SpanStatusCode } from "@opentelemetry/api";
import { AsyncLocalStorageContextManager } from "@opentelemetry/context-async-hooks";
import { TracerProvider, InMemorySpanExporter, SimpleSpanProcessor } from "@opentelemetry/sdk-trace";
import { MeterProvider, PeriodicExportingMetricReader, InMemoryMetricExporter, AggregationTemporality } from "@opentelemetry/sdk-metrics";
import { createRuntime } from "@openverb/runtime";
import { createObservedRuntime } from "@openverb/observability";

const exporter = new InMemorySpanExporter();
const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });
const metricExporter = new InMemoryMetricExporter(AggregationTemporality.CUMULATIVE);
const reader = new PeriodicExportingMetricReader({ exporter: metricExporter, exportIntervalMillis: 60_000 });
const meterProvider = new MeterProvider({ readers: [reader] });
assert.equal(context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable()), true);
assert.equal(trace.setGlobalTracerProvider(provider), true);
assert.equal(metrics.setGlobalMeterProvider(meterProvider), true);

const input = { type: "object", properties: { value: { type: "string" } }, required: ["value"], additionalProperties: false };
const verbs = [
  { id: "demo.read", version: "0.1.0", summary: "Read test data.", inputSchema: input, outputSchema: input,
    effects: [], visibility: "public", handler: "read" },
  { id: "demo.write", version: "0.1.0", summary: "Write test data.", inputSchema: input, outputSchema: input,
    effects: ["demo.write"], visibility: "public", handler: "write" },
  { id: "demo.fail", version: "0.1.0", summary: "Fail test action.", inputSchema: input, outputSchema: input,
    effects: [], visibility: "public", handler: "fail" },
];
const policy = async (verb) => verb.effects.length
  ? { decision: "deny", reasons: ["private policy reason"], code: "PRIVATE_DENIAL_CODE", message: "Private denial message." }
  : { decision: "allow", reasons: [] };
const config = { verbs, policy, handlers: {
  read: async (_context, args) => {
    await new Promise((resolve) => setTimeout(resolve, 5));
    assert.ok(trace.getActiveSpan());
    return trace.getTracer("demo-handler").startActiveSpan("demo.handler", (child) => {
      child.end();
      return args;
    });
  },
  write: async () => { throw new Error("Denied handler must not execute."); },
  fail: async () => { throw new Error("PRIVATE_FAILURE_MESSAGE"); },
} };
let calls = 0;
let forwarded;
const runtime = { introspect: () => verbs, execute(req, options) {
  calls++;
  forwarded = options;
  return createRuntime(config).execute(req);
} };
const request = (verbId) => ({ verbId, args: { value: "PRIVATE_ARGUMENT" },
  actor: { id: "PRIVATE_ACTOR", type: "user" }, context: { tenantId: "PRIVATE_TENANT" } });
const observed = createObservedRuntime({ runtime });
const statuses = [];
const execute = async (verbId, options) => {
  const result = await observed.execute(request(verbId), options);
  statuses.push(result.receipt.status);
  return result;
};

try {
  const extra = { approvalId: "PRIVATE_APPROVAL" };
  const successful = await execute("demo.read", extra);
  assert.equal(forwarded, extra);
  assert.deepEqual(successful.result, { value: "PRIVATE_ARGUMENT" });
  await Promise.all([execute("demo.read"), execute("demo.read")]);
  assert.equal((await execute("demo.write")).denied, true);
  assert.equal((await execute("demo.fail")).ok, false);
  assert.equal((await execute("PRIVATE_UNKNOWN_VERB")).ok, false);
  assert.equal(calls, 6);
  assert.deepEqual(statuses.sort(), ["denied", "error", "error", "ok", "ok", "ok"]);

  const originalError = new Error("PRIVATE_THROWN");
  const throwing = createObservedRuntime({ runtime: { introspect: () => verbs, execute: async () => { throw originalError; } } });
  await assert.rejects(throwing.execute(request("demo.read")), (error) => error === originalError);
  const malformed = { ok: true, receipt: null };
  const invalid = createObservedRuntime({ runtime: { introspect: () => verbs, execute: async () => malformed } });
  assert.equal(await invalid.execute(request("demo.read")), malformed);

  const privateSpans = exporter.getFinishedSpans().filter((span) => span.name === "openverb.execute");
  assert.equal(privateSpans.length, 8);
  const traceContents = JSON.stringify(privateSpans.map((span) => ({ attributes: span.attributes, events: span.events, status: span.status })));
  for (const secret of ["PRIVATE_ARGUMENT", "PRIVATE_ACTOR", "PRIVATE_TENANT", "PRIVATE_APPROVAL", "PRIVATE_UNKNOWN_VERB",
    "PRIVATE_FAILURE_MESSAGE", "PRIVATE_DENIAL_CODE", "Private denial message", "PRIVATE_THROWN", successful.receipt.executionId]) {
    assert.equal(traceContents.includes(secret), false, secret);
  }
  assert.equal(privateSpans.filter((span) => span.status.code === SpanStatusCode.OK).length, 3);
  assert.equal(privateSpans.filter((span) => span.status.code === SpanStatusCode.ERROR).length, 4);
  const denied = privateSpans.find((span) => span.attributes["openverb.execution.status"] === "denied");
  assert.equal(denied.status.code, SpanStatusCode.UNSET);
  assert.ok(denied.events.some((event) => event.name === "openverb.policy.denied"));
  const children = exporter.getFinishedSpans().filter((span) => span.name === "demo.handler");
  assert.equal(children.length, 3);
  for (const child of children) {
    assert.ok(privateSpans.some((span) => span.spanContext().spanId === child.parentSpanContext?.spanId));
  }

  const linked = createObservedRuntime({ runtime, includeExecutionId: true, includeErrorDetails: true });
  const linkedResult = await linked.execute(request("demo.fail"));
  const linkedSpan = exporter.getFinishedSpans().find((span) => span.attributes["openverb.execution.id"] === linkedResult.receipt.executionId);
  assert.equal(linkedSpan.attributes["openverb.error.message"], "PRIVATE_FAILURE_MESSAGE");

  const telemetryErrors = [];
  let fallbackCalls = 0;
  const unreliable = createObservedRuntime({
    runtime: { introspect: () => verbs, execute: (req) => { fallbackCalls++; return runtime.execute(req); } },
    tracer: { startActiveSpan(_name, _options, callback) { callback(null); throw new Error("Exporter unavailable."); } },
    meter: {
      createCounter() { throw new Error("Counter unavailable."); },
      createHistogram() { throw new Error("Histogram unavailable."); },
      createUpDownCounter() { throw new Error("Active counter unavailable."); },
    },
    onTelemetryError: (error) => telemetryErrors.push(error),
  });
  // A read handler expects an active span; give this deliberately failing telemetry test its own
  // simple compatible runtime response instead of invoking the traced application handler.
  let fallbackResponseCalls = 0;
  const fallbackResponse = { ok: false, error: "host error",
    receipt: { executionId: "fallback", verbId: "demo.fail", verbVersion: "0.1.0", status: "error" }, events: [] };
  const noRetry = createObservedRuntime({
    runtime: { introspect: () => verbs, execute: async () => { fallbackResponseCalls++; return fallbackResponse; } },
    tracer: { startActiveSpan(_name, _options, callback) { callback(null); throw new Error("Trace processor unavailable."); } },
    meter: {
      createCounter() { return { add() { throw new Error("Counter unavailable."); } }; },
      createHistogram() { return { record() { throw new Error("Histogram unavailable."); } }; },
      createUpDownCounter() { return { add() { throw new Error("Active counter unavailable."); } }; },
    },
    onTelemetryError: (error) => telemetryErrors.push(error),
  });
  assert.equal(await noRetry.execute(request("demo.fail")), fallbackResponse);
  assert.equal(fallbackResponseCalls, 1);
  assert.equal((await unreliable.execute(request("demo.fail"))).ok, false);
  assert.equal(fallbackCalls, 1);
  assert.ok(telemetryErrors.length >= 8);

  await meterProvider.forceFlush();
  const exported = metricExporter.getMetrics();
  const instruments = exported.at(-1).scopeMetrics.flatMap((group) => group.metrics);
  const find = (name) => instruments.find((instrument) => instrument.descriptor.name === name);
  const counts = find("openverb.execution.count").dataPoints;
  const totals = {};
  for (const point of counts) {
    const status = point.attributes["openverb.execution.status"];
    totals[status] = (totals[status] ?? 0) + point.value;
  }
  assert.deepEqual(totals, { ok: 3, denied: 1, error: 3, exception: 1, invalid_response: 1 });
  const durations = find("openverb.execution.duration").dataPoints;
  assert.equal(durations.reduce((sum, point) => sum + point.value.count, 0), 9);
  assert.ok(durations.every((point) => point.value.sum >= 0));
  assert.ok(find("openverb.execution.active").dataPoints.every((point) => point.value === 0));
  const allowed = new Set(["openverb.verb.id", "openverb.verb.version", "openverb.verb.registered", "openverb.execution.status"]);
  assert.ok(instruments.every((metric) => metric.dataPoints.every((point) => Object.keys(point.attributes).every((key) => allowed.has(key)))));
  console.log("Verified actual OpenTelemetry spans and metrics, parent context, policy denials, exceptions, privacy defaults, and failure-isolated execution.");
} finally {
  await meterProvider.shutdown();
  await provider.shutdown();
  metrics.disable();
  trace.disable();
  context.disable();
}
