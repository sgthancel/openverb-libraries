# OpenVerb Idempotency

Persist execution claims to prevent duplicate OpenVerb action execution when a client retries the same request.

```sh
npm install @openverb/idempotency @openverb/runtime@2.0.0-beta.3
```

```js
import { IdempotencyStore, createIdempotentRuntime } from "@openverb/idempotency";

const store = new IdempotencyStore("idempotency.sqlite");
const keyed = createIdempotentRuntime({
  runtime,
  store,
  authorize: async ({ verb, request }) =>
    (await applicationPolicy(verb, request.actor, request.context)).decision === "allow",
});

const result = await keyed.execute({
  verbId: "record.write",
  args: { id: "001", value: "example" },
  actor: { id: "alice", type: "user", roles: ["editor"] },
  context: { tenantId: "workspace", planId: "editor" },
}, { key: "request-001" });
console.log(result);
store.close();
```

Use a stable key of up to 256 characters for each logical action. Keys are scoped to the authenticated actor type, actor ID, and tenant. A fingerprint binds the complete JSON request and verb definition, including its version. Object field order is irrelevant. Reusing a key for different input or a changed definition returns a conflict.

| Status | Meaning |
| --- | --- |
| completed | The response is recorded. `replayed` indicates whether it came from the existing claim. |
| in_progress | An execution has claimed the key and has yet to record its response. |
| conflict | The key belongs to a different request or verb definition. |
| unauthorized | Current host authorization denied access to the request or saved response. |
| uncertain | The executor threw or returned an unrecordable response. The key remains claimed. |

Completed responses include the original runtime receipt and events, including runtime-denied or failed results. Replays do not execute handlers or create new runtime receipts. The supplied authorization callback runs on every request, including replays. Hosts must authenticate identities and authorize access to stored results before calling the wrapper.

The SQLite database atomically claims each scoped key across instances using the same local file. Claims and completed responses survive restarts. A crash after a claim can leave it in progress indefinitely, and a failure while saving a result can also leave an unresolved claim. Review external effects before issuing a new key. This package does not provide atomic transactions across external services. Records are retained indefinitely and may contain sensitive execution results; the host owns storage access, retention and backup. Close the store after active calls finish.

Requires Node.js 22.13 or newer with built-in SQLite. The demo checks concurrent claims, conflict detection, authorization, durable replay, failed execution, and uncertain outcomes through the published OpenVerb runtime.
