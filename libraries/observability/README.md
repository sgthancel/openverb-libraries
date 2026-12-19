# OpenVerb Observability

Instrument a host's existing OpenVerb runtime with the standard OpenTelemetry JavaScript API. A wrapper preserves runtime results, policies, receipts, errors and extra host execution options.

```js
import { createObservedRuntime } from "@openverb/observability";

const observed = createObservedRuntime({
  runtime,
  includeExecutionId: true,
});
const result = await observed.execute(request);
```

Initialize the application's OpenTelemetry tracing and metrics SDK before creating the wrapper. The package uses the registered global providers by default; a host may also pass its own `tracer` and `meter`. It does not configure an exporter or send telemetry independently. See the [OpenTelemetry JavaScript instrumentation guide](https://opentelemetry.io/docs/languages/js/instrumentation/).

## Telemetry

| Instrument | Data |
| --- | --- |
| `openverb.execute` | Active span for one execution attempt. |
| `openverb.execution.count` | Completed attempts grouped by known verb and outcome. |
| `openverb.execution.duration` | Monotonic wall-clock duration histogram in seconds. |
| `openverb.execution.active` | Current in-flight execution count. |

Outcomes distinguish successful calls, policy denials, runtime errors, exceptions and malformed responses. A denial is recorded as an explicit outcome with an unset span status so expected authorization restrictions are distinguishable from execution errors. Standard matching-receipt runtime events are emitted on the span without their payloads.

Metric attributes contain only the known verb ID, version, registration flag and outcome where applicable. The wrapper snapshots runtime introspection at creation; unknown request IDs share one bounded label. Recreate the wrapper when the runtime's registered definitions change.

Execution IDs, actor IDs, tenant IDs, request arguments, results and event payloads are excluded from metrics. Request arguments, results, actor IDs, tenant IDs and event payloads are also excluded from traces. Set `includeExecutionId: true` for receipt correlation on spans and `includeErrorDetails: true` to include runtime error details, denial codes and exception diagnostics. These options may expose identifiers or sensitive messages to the host's configured trace destination.

The wrapper preserves application execution if instrumentation throws, and never retries an action as part of telemetry recovery. Optionally provide `onTelemetryError(error)` to observe instrumentation errors.

```sh
npm install @openverb/observability @opentelemetry/api
```

Requires Node.js 22 or newer. The packaged demo uses the published OpenVerb Runtime 2.0.0-beta.3, OpenTelemetry API 1.10.0, and OpenTelemetry tracing, metrics, and async-context SDK packages 3.2.0 with in-memory exporters.
