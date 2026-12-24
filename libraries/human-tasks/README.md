# OpenVerb Human Tasks

Collect a human choice mid-workflow and store it durably in SQLite. Requires Node.js 22.13 or newer.

```js
import { HumanTaskStore } from "@openverb/human-tasks";

const tasks = new HumanTaskStore("tasks.sqlite", { authorize: hostAuthorizer });
const scope = { tenantId: "shop", id: "order-001:warehouse" };
tasks.request({ ...scope, actor: worker, assigneeId: operator.id,
                prompt: "Choose a fulfillment warehouse", choices: ["east", "west"] });
tasks.respond({ ...scope, actor: operator, answer: "west" });
const task = tasks.get({ ...scope, actor: worker });
tasks.close();
```

The application supplies authenticated actors and a synchronous authorizer for request, read, and respond. Each task ID binds a tenant, assignee, prompt, and ordered choices. Only the assigned user can respond. Exact repeats reuse the task or answer, and conflicting repeats fail. Completing a task supplies data. Runtime policy and approvals still govern downstream actions.

## Runnable workflow

The example checkpoints a warehouse-choice request, queues its real execution receipt through Notifications, and pauses while the task is pending. After reopening the stores and recording a fixture answer, it resumes the same workflow without changing its input. It verifies one inbox notification and one warehouse assignment across retries. The demo uses a local test inbox and a simulated operator.

```sh
npm install @openverb/human-tasks @openverb/checkpoints@0.1.0 @openverb/notifications@0.1.0 @openverb/workflows@0.1.0
node node_modules/@openverb/human-tasks/examples/warehouse.mjs
```

Each store commits separately. Hosts own notification reconciliation after interrupted writes, user authentication, retention, and delivery routing. Checkpoints can report uncertain progress if a worker stops inside an action.
