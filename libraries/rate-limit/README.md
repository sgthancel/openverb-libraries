# OpenVerb Rate Limit

Enforce host-configured action quotas using OpenVerb runtime policy decisions.

```sh
npm install @openverb/rate-limit @openverb/runtime@2.0.0-beta.3
```

```js
import { createRuntime } from "@openverb/runtime";
import { RateLimiter, createRateLimitPolicy } from "@openverb/rate-limit";

const limiter = new RateLimiter({
  rules: [
    { id: "tenant-budget", scope: "tenant", limit: 1000, windowMs: 60_000 },
    { id: "writes", scope: "tenant-actor", limit: 10, windowMs: 60_000,
      verbIds: ["record.write"] },
  ],
});

const runtime = createRuntime({
  verbs,
  handlers,
  policy: createRateLimitPolicy({ policy: applicationPolicy, limiter }),
});
```

Each permitted policy evaluation consumes one unit across all matching rules. Quotas support global, tenant, actor, and tenant-actor scopes. Rules may select specific verb IDs or apply to every action. Multiple selected verbs share the rule's quota. Fixed windows begin at Unix epoch multiples of the configured window length. Capacity resets at the next window boundary, so bursts around boundaries are possible.

The wrapper preserves ordinary policy denials and denies exhausted quota with `RATE_LIMIT_EXCEEDED`. A quota is consumed before the handler executes, including when a handler subsequently fails. Direct callers can use `limiter.consume({ verb, actor, context })` to get remaining quota and reset times on success, or the exhausted rule IDs and retry delay on denial. Denied evaluations consume no quota. Missing authenticated scope identifiers produce errors.

This is a bounded in-memory limiter for one Node.js process. State resets on process restart. Share one limiter instance among the runtimes that should share quotas. It fails closed with `RATE_LIMIT_CAPACITY` when the configurable bucket capacity is reached and expired buckets cannot free sufficient space. Hosts authenticate actor and tenant identities and configure rules using trusted application configuration. Distributed quota enforcement requires shared state across instances.

Requires Node.js 22 or newer. The included demo exercises the actual OpenVerb runtime, concurrent requests, policy denials, shared rule budgets, expiration, and capacity limits.
