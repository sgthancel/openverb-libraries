# OpenVerb Job Queue

Persist OpenVerb workflow jobs in a local SQLite database and process them with bounded concurrent workers.

```js
import { WorkflowJobQueue } from "@openverb/job-queue";

const queue = new WorkflowJobQueue({
  path: "workflow-jobs.sqlite",
  runtime,
  concurrency: 2,
});

const job = queue.enqueue({
  document: workflowDocument,
  inputs: { id: "001" },
  actor: { id: "worker", type: "service" },
  context: { tenantId: "workspace" },
  priority: 10,
});
await queue.drain();
console.log(queue.get(job.id));
queue.close();
```

Jobs retain a JSON workflow snapshot, priority, earliest execution time, worker claim, status and actual workflow report with receipts. Provide a unique ID or let the queue generate one. Duplicate IDs are rejected. Use `notBefore` (epoch milliseconds) for delayed jobs. Higher priorities run first among due jobs.

`drain({ limit })` processes up to the specified number of due jobs with configured concurrency. Multiple queue instances can share one local SQLite database; each claim is an atomic SQL update. `start({ pollMs, limit })` begins automatic polling, and `stop()` stops future polling cycles. An active drain may finish its remaining claimed/eligible jobs. Close the queue after polling and active drains have stopped.

Use `get(id)`, `list({ status, limit })`, and `cancel(id)` for tracking and queued-job cancellation. Running jobs cannot be cancelled mid-execution. Jobs transition to succeeded, denied, blocked, failed, cancelled, or interrupted. The existing runtime authorizes each verb. An optional host `resolveExecution(job)` callback can supply a current runtime, actor and context.

Jobs are not automatically retried. After a crash, abandoned running claims remain recorded so uncertain external effects cannot be repeated silently. Once the host establishes that a worker will not resume, use `markInterrupted(id, workerId)` to mark its claim interrupted. The host must review partial effects before enqueuing a replacement job. The optional `onJob` callback receives the completed job and a `stored` flag; a false flag means execution completed but final database recording failed. Notification errors do not re-execute jobs.

The database contains full workflow inputs and reports. The host controls access, storage, job admission, and runtime credentials. This is a local SQLite queue; distributed deployments with external effects require their own operational coordination and idempotent handlers.

Requires Node.js 22.13 or newer for the built-in SQLite API. Uses the published `@openverb/workflows@0.1.0` package.

```sh
npm install @openverb/job-queue
```
