# OpenVerb Workflow Evidence

Create one artifact manifest containing a JSON run summary and a CSV of its matching receipts.

```js
import { createWorkflowEvidence } from "@openverb/workflow-evidence";

const manifest = await createWorkflowEvidence({
  result: finishedRun, tenantId, receiptStore, artifactStore,
});
```

Supply a completed Workflows or Checkpoints result, the intended tenant ID, and host-authorized stores. Each referenced receipt must match the run summary's execution ID, verb, receipt status, and tenant. Validation finishes before either file is written. The files omit actor and tenant identifiers and execution payloads. The host still controls sharing because verb and receipt IDs are operational metadata.

The files are written independently. A storage failure can leave an unreferenced artifact for the host to clean up. Each successful call creates fresh artifact references.

The demo records an allowed read and a denied update, adds an unrelated receipt to the same store, and verifies that the reopened packet includes only the two matching receipts.

```sh
npm install @openverb/workflow-evidence @openverb/artifact-manifest@0.1.0 @openverb/artifacts@0.1.0 @openverb/receipt-store@0.1.0 @openverb/workflows@0.1.0
node node_modules/@openverb/workflow-evidence/examples/evidence-packet.mjs
```
