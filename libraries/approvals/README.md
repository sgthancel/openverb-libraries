# OpenVerb Approvals

Create expiring, single-use human approval requests for exact OpenVerb execution requests. Integrates with the published JavaScript runtime and an existing host policy.

```js
import { ApprovalStore, createApprovalRuntime } from "@openverb/approvals";

const approvals = new ApprovalStore({
  authorizeReviewer: async ({ reviewer, approval }) =>
    reviewer.roles?.includes("approver") &&
    approval.request.context.tenantId === "workspace",
});
const runtime = createApprovalRuntime({
  verbs, handlers, policy: applicationPolicy, approvals,
  requiresApproval: ({ verb }) => verb.effects.includes("record.write"),
});

const pending = runtime.requestApproval(request, { ttlMs: 60_000 });
// Render pending.verb and pending.request to the authenticated human reviewer.
await approvals.decide(pending.id, {
  reviewer: authenticatedReviewer, decision: "approve", reason: "Reviewed the change",
});
const result = await runtime.execute(request, { approvalId: pending.id });
```

The store records the complete verb definition and request, including arguments, actor, and context. A stable SHA-256 fingerprint binds the reviewed payload. JSON key order does not affect matching; changed values, actor, context, definition or version invalidate the match. Input arguments are validated when the approval is requested. The host supplies an authenticated human reviewer and an explicit reviewer-authorization callback.

Approvals start pending and can be approved, denied, expired, or consumed. The default TTL is five minutes and may be configured or overridden per request. Timestamps are epoch milliseconds. Each approval can be consumed once, including when the subsequently executed handler fails. Concurrent decisions and execution attempts cannot reuse an approval within the same store. A mismatched request leaves a matching unused approval available until expiration.

The runtime wrapper runs the existing application policy before the approval gate. Human approval cannot override a base-policy denial. A host approval predicate determines which requests require review. The approval ID is passed through a separate trusted execution option, independent of request arguments and context. Each execution has an independent runtime receipt and event stream. The runtime beta uses a shared schema compiler; use unique schema IDs for independently registered definitions to avoid its duplicate-ID error.

The initial store is in-memory and intended for a single host process. Records, including expired records, are retained for the life of the store. The host owns identity authentication, reviewer access, secure storage of reviewed values, and any external-state checks necessary before performing an approved effect. Approval only binds the supplied request and definition; it cannot guarantee that external resources remain unchanged.

Requires Node.js 22 or newer. Uses the published OpenVerb Runtime 2.0.0-beta.3, Manifest Validator 0.1.0, and AJV. The example additionally uses the official OpenVerb Policy Engine 2.0.0-beta.3 and Conformance 0.1.0.

```sh
npm install @openverb/approvals
```
