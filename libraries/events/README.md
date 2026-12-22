# OpenVerb Events

Publish completed runtime events to host-configured asynchronous subscribers.

```sh
npm install @openverb/events @openverb/runtime@2.0.0-beta.3
```

```js
import { createRuntime } from "@openverb/runtime";
import { EventBus, createEventRuntime } from "@openverb/events";

const bus = new EventBus();
const subscription = bus.subscribe({
  types: ["record.*"],
  tenantId: "workspace",
  status: "ok",
  includeData: true,
}, async ({ event, receipt }) => {
  await updateApplication(event, receipt);
});

const observed = createEventRuntime({
  runtimeFactory: () => createRuntime({ verbs, handlers, policy }),
  bus,
  onDispatch: (report) => console.log(report),
});
const response = await observed.execute(request);
subscription.unsubscribe();
```

Subscribe to exact event types, namespace prefixes such as `record.*`, or all events with `*`. Optional filters select a tenant, verb ID or receipt outcome (`ok`, `denied`, `error`). Subscribers receive event type, timestamp and execution ID together with a copy of the original receipt fields. Enable `includeData` explicitly to receive event payloads. Hosts create subscriptions and enforce authorization for access to execution metadata and payloads.

The bus dispatches the event array returned by the runtime after execution completes. It validates the entire batch and each event's receipt correlation before dispatch. Events within a single execution are delivered in array order, with matching subscribers invoked concurrently for each event. Subscriber exceptions are recorded in a dispatch report and other subscribers still receive events. A subscription matching multiple patterns receives an event once. Subscription changes apply to subsequent publish calls.

Provide a factory that creates a fresh runtime for each execution. The supported runtime version associates its execution ID and event collection with the runtime instance. The wrapper returns the unchanged runtime response after delivery attempts complete. The optional observer receives a report with counts and subscriber failure identifiers. Use `bus.publishExecution(response)` directly to dispatch an existing execution response. Delivery is in process and awaited, so use responsive subscribers. Concurrent executions may interleave. The bus provides no durable queue, automatic retries or event deduplication; repeated publication delivers events again. For durable execution jobs or metrics, see the OpenVerb Job Queue and Observability libraries.

Requires Node.js 22 or newer. The included demo checks real runtime policy, custom and error events, subscriber isolation, filtering, failure reporting, and concurrent execution.
