# OpenVerb Action Plan

Build an ordered, read-only review from concrete OpenVerb actions. The review copies the validated arguments, declared effects, version, and manifest confirmation flags. Use it to show a person which records and values a workflow will act on.

```js
import { createActionPlan } from "@openverb/action-plan";

const plan = createActionPlan({
  actions: [{ verb: "orders.fulfill", params: { order_id: "sale-001" } }],
  definitions: trustedVerbDefinitions,
});
console.log(plan.steps);
```

Supply trusted runtime definitions and already resolved actions. Select conditional branches and resolve action inputs in your host or workflow before review. Actions that depend on a previous result can be reviewed once that result exists. The planner validates JSON Schema structure with AJV (without format assertions). Approval flags describe the manifest. Hosts can require additional approvals. Execute through the runtime to enforce policy, authorize actions, check live state and produce receipts. Display or retain plan arguments according to your application's data policy.

The `examples/review.mjs` stdin example reads a JSON object containing `actions` and `definitions`. The repository's `examples/action-plan/verify.py` uses that entry point with the published Python Sales and Purchasing dependencies to review real requests before their handlers run.
