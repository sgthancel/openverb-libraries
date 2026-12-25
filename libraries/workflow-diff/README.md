# OpenVerb Workflow Diff

Compare two completed summaries from `@openverb/workflow-report` and see which steps changed outcome.

```js
import { compareWorkflowSummaries } from "@openverb/workflow-diff";
const diff = compareWorkflowSummaries(baselineSummary, candidateSummary);
```

The result reports changed step statuses and receipt statuses, with receipt IDs for context. Fresh receipt IDs alone leave the comparison unchanged. If the ordered verb layouts differ, the result identifies the first differing position. Compare runs of the same workflow and input scenario when diagnosing a policy or deployment change. The summaries do not contain enough information to compare action inputs, outputs, or side effects.

The example runs an actual OpenVerb workflow with two policies, stores the Workflow Report summaries with Artifacts, and compares the recovered reports. It verifies a denied write and a downstream step that never ran.

```sh
npm install @openverb/workflow-diff @openverb/workflows@0.1.0 @openverb/workflow-report@0.1.0 @openverb/artifacts@0.1.0
node node_modules/@openverb/workflow-diff/examples/policy-diff.mjs
```
