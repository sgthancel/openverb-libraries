# OpenVerb Notifications

Queue execution and approval notifications for host-managed channels using a local SQLite outbox.

```sh
npm install @openverb/notifications
```

```js
import { NotificationOutbox, createNotificationReceiptHook } from "@openverb/notifications";

const outbox = new NotificationOutbox({
  path: "notifications.sqlite",
  routes: [{
    id: "reviewer-inbox",
    tenantId: "workspace",
    channelId: "inbox",
    kinds: ["execution.error", "approval.pending"],
  }],
  channels: {
    inbox: async ({ id, notification }) => saveInboxMessage(id, notification),
  },
});

const onReceipt = createNotificationReceiptHook({
  outbox,
  onError: (error) => reportOutboxFailure(error),
});
// Pass onReceipt to createRuntime({ verbs, handlers, policy, onReceipt }).
// Supply an actual approval record from @openverb/approvals after a state change.
outbox.enqueueApproval(approval);
await outbox.drain();
outbox.close();
```

Each route selects an exact tenant, channel, supported notification kinds, and optionally a verb ID. Hosts configure channels for an application inbox, email, messaging service or another delivery mechanism. The package invokes these handlers with a stable delivery ID, attempt count, route ID and notification metadata.

Supported notification kinds are `execution.ok`, `execution.denied`, `execution.error`, `approval.pending`, `approval.approved`, `approval.denied`, `approval.consumed` and `approval.expired`. Call `enqueueReceipt(receipt)` or `enqueueApproval(approval)` with the original OpenVerb record. The receipt hook handles enqueue errors through the supplied error callback while preserving runtime outcomes.

Notifications contain only the event identifier, kind, timestamp, tenant ID, actor ID, verb ID and verb version. Execution arguments, results, approval reasons and transport error contents are excluded. Duplicate events for the same route are claimed atomically and return the original delivery ID. Conflicting payloads are rejected.

`drain({ limit })` claims up to the requested number of queued deliveries and awaits each host handler. Multiple outbox instances can share a local SQLite file. Use `get(id)` and `list({ status, limit })` to inspect delivery progress. A channel resolves to acknowledge delivery and throws on failure. Failures retain a generic error code and are never retried automatically. Use `retry(id)` only after the host reviews the outcome; retries retain the same delivery ID for channel-side deduplication. A crash can leave a delivery marked delivering; after verifying that the previous worker has stopped, use `recoverInterrupted(id, owner)` to mark it failed for review.

The host authenticates source records and owns channel destinations, database access, retention and transport credentials. Keep channel and route IDs stable for existing queued notifications. This local outbox cannot establish exactly-once delivery across external services. Close the store when delivery calls have finished.

Requires Node.js 22.13 or newer for built-in SQLite. The demo uses actual OpenVerb runtime receipts and approval records with test delivery handlers.
