# OpenVerb Replay

Capture named execution fixtures from an actual OpenVerb JavaScript runtime and replay them against a fresh test runtime to detect behavioral changes between releases.

```js
import { createReplayRecorder, replayCorpus } from "@openverb/replay";

const recorder = createReplayRecorder({ runtime: baselineRuntime });
await recorder.record("read item", {
  verbId: "item.read",
  args: { id: "001" },
  actor: { id: "tester", type: "user" },
  context: { tenantId: "fixture" },
});

const corpus = JSON.parse(JSON.stringify(recorder.snapshot()));
const report = await replayCorpus({
  corpus,
  runtime: candidateRuntime,
  allowedEffects: ["item.read"],
});
if (!report.ok) console.error(report.cases);
```

A version 1 replay corpus contains the runtime's original verb definitions and ordered named requests and responses. Recording uses the actual runtime and captures its result, denial or error, receipt, and events. Each request must use portable JSON data and a declared verb; names must be unique. The recorder executes the request once and cannot record concurrently. An execution that throws outside the runtime response contract or cannot be serialized is marked as an invalid capture rather than silently omitted.

Use `validateReplayCorpus(corpus)` to validate the recording before replay. It checks original request/receipt association, schema results, policy evidence and duplicate execution IDs using the published Manifest Validator and Policy Audit libraries.

Replay requires a host-provided test runtime. It compares status, result, denial or error, UI hints, and event types and payloads. The standard volatile execution IDs, timestamps and durations are excluded from behavioral equality, while receipt identity and uniqueness are checked on each actual execution. A new verb version may pass when behavior is unchanged; both versions appear in the report.

The caller explicitly lists the effects permitted for the test. Replay rejects the entire corpus before execution if a recorded or current declared effect is absent from that allowlist. Use isolated application state and test credentials: replay performs real runtime actions and never bypasses the target runtime's policy. It stops after the first difference by default, marking remaining fixtures as not run. For isolated suites, set `continueOnMismatch: true` to collect downstream differences.

The corpus includes arguments, results, actor and context data, and events. Keep it in an appropriate host-controlled storage location and use deterministic fixture data. Domain-generated identifiers, timestamps, or other changing values inside results or event payloads are compared as recorded. The package does not replay external state or reconstruct a runtime automatically.

```sh
npm install @openverb/replay
```

The example additionally uses the published OpenVerb Diagrams adapter 0.1.0 and Runtime 2.0.0-beta.3.
