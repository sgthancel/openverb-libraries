# OpenVerb Checkpoints

Persist action results and receipts while an OpenVerb .ov workflow runs. Resume from saved execution progress using the published workflow runner's normal parsing, conditions and variable resolution.

```sh
npm install @openverb/checkpoints
```

```js
import { CheckpointStore } from "@openverb/checkpoints";

const store = new CheckpointStore("workflow-checkpoints.sqlite");
const options = {
  id: "workflow-run-001",
  document,
  runtime,
  actor: { type: "user", id: "editor" },
  context: { tenantId: "workspace" },
  inputs: { value: "example" },
  authorize: async (workflow) => canAccessWorkflow(workflow),
};

const first = await store.run({ ...options, maxNewActions: 1 });
const final = await store.run(options);
console.log(first, final);
store.close();
```

The workflow ID binds the exact document, input values, actor, context, declared libraries and runtime verb definitions. Use the same settings on every resume. The host supplies a current authorization callback for every run, including access to saved results. The existing runtime policy authorizes actions that execute for the first time.

The package uses the published OpenVerb Workflows runner. On resume, it re-evaluates the document from the beginning, returning recorded results to the runner for previously executed actions. This reconstructs outputs and condition decisions without repeating their handlers. Skipped actions do not consume the new-action budget. The runtime must provide distinct execution IDs, such as through `createWorkflowRuntime` from `@openverb/workflows`.

| Status | Meaning |
| --- | --- |
| paused | New-action budget reached. Resume with the same options. |
| finished | The workflow returned its final report, which may contain a successful, denied, blocked or error outcome. |
| in_progress | Another worker has claimed this workflow. |
| conflict | The ID belongs to a different workflow configuration. |
| unauthorized | Host authorization refused access. |
| uncertain | An action claim has no reliable stored result or progress cannot be reconciled. |

SQLite claims each action before the handler is called and records the result afterward. A stopped owner remains marked running. Once the host establishes that the old worker cannot continue, call `recoverInterrupted(id)`. If no action is unresolved, the workflow can resume. An unresolved action leaves the workflow uncertain and requires external-effect reconciliation before a replacement run is considered. This does not provide atomic transactions across external systems.

The database contains results and receipts, which may contain sensitive data. The host controls authentication, storage access, backup and retention. Workflows are retained until the host manages their database. Use one local database file per application as appropriate. Close the store after active execution calls finish.

Requires Node.js 22.13 or newer for built-in SQLite. The example checks actual .ov execution, concurrent ownership, persistent resume, returned variables, conditions, denial and interruption recovery.
