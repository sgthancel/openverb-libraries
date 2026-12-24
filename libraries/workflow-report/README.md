# OpenVerb Workflow Report

Turn a Workflows or Checkpoints result into a JSON status summary for a run history, inbox, or downloadable report.

```js
import { summarizeWorkflow } from "@openverb/workflow-report";

const summary = summarizeWorkflow(checkpointResult);
console.log(summary.status, summary.stoppedAt, summary.steps);
```

Finished runs include step statuses, counts, the stopping point, and available receipt IDs. Intermediate checkpoint states show only the state and completed-action count when supplied. The summary leaves out inputs, outputs, actor and tenant fields, policy reasons, and error text. Verb IDs and receipt IDs are still operational metadata. The host controls who can see the summary and follow a receipt link. The summary describes the runner result and does not authenticate receipts.

The installed example pauses an actual checkpointed workflow, resumes it to a runtime policy denial, and stores its summary as a JSON artifact. It checks that the completed action was executed once and that the saved report leaves out the workflow data.

```sh
npm install @openverb/workflow-report @openverb/checkpoints@0.1.0 @openverb/workflows@0.1.0 @openverb/artifacts@0.1.0
node node_modules/@openverb/workflow-report/examples/checkpoint-report.mjs
```
