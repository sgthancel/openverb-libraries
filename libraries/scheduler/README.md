# OpenVerb Scheduler

Schedule actual OpenVerb workflows using the published Workflows package. Supports one-time execution, fixed intervals and timezone-aware cron expressions.

```js
import { WorkflowScheduler } from "@openverb/scheduler";

const scheduler = new WorkflowScheduler({ runtime, onRun: (run) => console.log(run.status) });

scheduler.schedule({
  id: "daily-report",
  timing: { type: "cron", expression: "0 9 * * *", timeZone: "America/New_York" },
  document: reportWorkflow,
  inputs: { format: "csv" },
  actor: { id: "report-service", type: "service" },
  context: { tenantId: "workspace" },
});

scheduler.start({ pollMs: 1000 });
// scheduler.stop() stops polling.
```

| Timing | Behavior |
| --- | --- |
| `{ type: "once", at }` | Run once when its epoch-millisecond timestamp is due. |
| `{ type: "interval", everyMs, startAt? }` | Fixed interval in milliseconds, initially due at startAt or one interval after creation. |
| `{ type: "cron", expression, timeZone?, startAt? }` | Five- or six-field cron expression, default timezone UTC, first occurrence strictly after the start timestamp or creation. |

Use `runDue(now?)` for explicit host-driven ticks or `start({ pollMs })` and `stop()` for automatic polling. Pending schedules are dispatched in due-time order, sequentially, and concurrent ticks are rejected. A recurring schedule with missed occurrences runs once, then advances to the next occurrence after completion. Failed or denied occurrences are recorded and are not immediately retried. The next scheduled recurrence remains eligible.

Use `get(id)`, `list()`, and `cancel(id)` to inspect or cancel schedules. Cancellation and stopping polling prevent future dispatch but do not interrupt an occurrence already in progress. Schedule IDs are unique for the life of the store. The scheduler retains the latest run and its actual workflow report, including receipts, for each schedule. An optional `onRun` callback can persist historical reports; notification failures do not retry an execution. Workflow validation and policy enforcement happen at dispatch.

The host authenticates schedule creation and manages runtime access. The schedule snapshots actor, context, inputs, and document data. An optional `resolveExecution({ schedule, occurrence })` callback may supply a current runtime, actor, and context for each run so the host can refresh identity or authorization data. The existing OpenVerb policy still decides each action.

The initial scheduler is in-memory and single-process. It does not persist schedules across restarts, coordinate distributed workers, or guarantee exactly-once effects across process failures.

Requires Node.js 22 or newer. Uses the published `@openverb/workflows@0.1.0` library and [cron-parser 5.10.7](https://www.npmjs.com/package/cron-parser/v/5.10.7).

```sh
npm install @openverb/scheduler
```
