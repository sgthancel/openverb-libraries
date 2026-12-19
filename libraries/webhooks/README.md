# OpenVerb Webhooks

Authenticate incoming webhook deliveries and route them to a host-selected OpenVerb workflow. The built-in verifier uses the official [Standard Webhooks v1 HMAC specification](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md) and JavaScript SDK.

```js
import { createStandardWebhookVerifier, createWebhookRouter, createWebhookHandler } from "@openverb/webhooks";

const router = createWebhookRouter({
  routes: [{
    id: "orders",
    verify: createStandardWebhookVerifier({ secrets: [process.env.ORDER_WEBHOOK_SECRET] }),
    runtime,
    document: orderWorkflow,
    actor: { id: "order-service", type: "service" },
    context: { tenantId: "workspace" },
    onDelivery: (result) => saveWorkflowReport(result),
  }],
});
const POST = createWebhookHandler({ router, routeId: "orders" });
```

The host selects a route from its HTTP endpoint configuration. Each route owns its verifier, runtime, workflow document, actor and context. The sender's body cannot select those values. Use a separate signing secret for each endpoint. The built-in verifier accepts one or more Standard Webhooks `whsec_` keys containing 24–64 bytes of base64-encoded secret material, supports signature rotation, and enforces the SDK's five-minute timestamp tolerance. It verifies the original body bytes before parsing UTF-8 JSON.

The default workflow inputs include `event` (the authenticated payload) and `webhook` (the delivery ID and route ID). Static inputs can be supplied, or a host `mapInputs({ payload, deliveryId, routeId })` callback can return a custom input object. Other providers can be integrated with a host-supplied verifier that validates the provider's signature and replay timestamp and returns a trusted unique `{ id, payload }`. The caller is responsible for authenticating those custom deliveries.

## Delivery handling

Pass raw bytes and original single-value headers to `router.dispatch({ routeId, headers, body })`, or use `createWebhookHandler` with a standard Fetch API Request. The HTTP adapter accepts POST, bounds the streamed body (default 1 MiB), and returns a minimal acknowledgement. It does not disclose workflow arguments, results, error messages, or receipt details to the sender.

A verified delivery is claimed atomically before workflow execution. A repeated ID and body is acknowledged without rerunning the workflow, including concurrent deliveries. A repeated ID with different bytes is rejected. A processed delivery is acknowledged even if the workflow is denied or fails, because a workflow can have completed earlier effects. The host receives its actual workflow outcome and receipts through the dispatch result or the optional `onDelivery` callback.

The default `MemoryWebhookStore` is a single-process store with 24-hour completed-delivery retention and capacity of 10,000 entries. Pending claims remain reserved until completed. Capacity exhaustion rejects new deliveries. A host can supply a durable store with atomic `claim({ routeId, deliveryId, digest })` and `complete({ routeId, deliveryId, digest, outcome })` operations. Claim statuses are claimed, duplicate, conflict, or capacity. Duplicate replies include previousStatus and inProgress. The digest is SHA-256 of the exact body bytes. Expired completed entries may be reclaimed, so deduplication only covers the configured retention period. Store failures before claiming prevent execution, and completion failures are reported without retrying any workflow.

Runtime policies still authorize every actual verb. The host controls route registration, secrets, authorization and retention. The package does not create an HTTP server or guarantee atomic external effects across process crashes.

Requires Node.js 22 or newer. Uses `@openverb/workflows@0.1.0` and the published `standardwebhooks@1.4.2` SDK.

```sh
npm install @openverb/webhooks
```
