import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CheckpointStore } from "@openverb/checkpoints";
import { NotificationOutbox } from "@openverb/notifications";
import { createWorkflowRuntime } from "@openverb/workflows";
import { HumanTaskStore } from "@openverb/human-tasks";

const root = mkdtempSync(join(tmpdir(), "openverb-human-tasks-"));
const scope = { tenantId: "shop", id: "order-001:warehouse" };
const worker = { id: "fulfillment", type: "service" };
const assignee = { id: "operator", type: "user" };
const schema = key => ({ type: "object", properties: { [key]: { type: "string" } },
                         required: [key], additionalProperties: false });
const verbs = [
  { id: "warehouse.request", version: "0.1.0", summary: "Ask the operator for a warehouse.",
    inputSchema: schema("taskId"), outputSchema: schema("taskId"),
    effects: ["warehouse.request"], visibility: "public", handler: "request" },
  { id: "warehouse.assign", version: "0.1.0", summary: "Record the selected warehouse.",
    inputSchema: schema("taskId"), outputSchema: schema("warehouse"),
    effects: ["warehouse.assign"], visibility: "public", handler: "assign" },
];
const document = { version: "1.0", permissions: verbs.map(verb => verb.id), actions: [
  { verb: "warehouse.request", params: { taskId: scope.id }, returns: "selection" },
  { verb: "warehouse.assign", params: { taskId: "${selection.taskId}" }, returns: "assignment" },
] };
const delivered = [];
const assignments = [];
let requests = 0;

function open() {
  const tasks = new HumanTaskStore(join(root, "tasks.sqlite"), {
    authorize: ({ operation, tenantId, actor }) => tenantId === scope.tenantId &&
      (actor.id === worker.id ? operation !== "respond" : actor.id === assignee.id && operation !== "request"),
  });
  const checkpoints = new CheckpointStore(join(root, "checkpoints.sqlite"));
  const outbox = new NotificationOutbox({
    path: join(root, "outbox.sqlite"),
    routes: [{ id: "warehouse-inbox", tenantId: scope.tenantId, channelId: "operator",
               kinds: ["execution.ok"], verbId: "warehouse.request" }],
    channels: { operator: async delivery => { delivered.push(delivery); } },
  });
  const runtime = createWorkflowRuntime({
    verbs,
    policy: async () => ({ decision: "allow", reasons: ["fixture"] }),
    handlers: {
      request: async (_context, { taskId }) => {
        requests++;
        tasks.request({ ...scope, id: taskId, actor: worker, assigneeId: assignee.id,
                        prompt: "Which warehouse should fulfill order 001?", choices: ["east", "west"] });
        return { taskId };
      },
      assign: async (_context, { taskId }) => {
        const task = tasks.get({ ...scope, id: taskId, actor: worker });
        if (task?.status !== "completed") throw new Error("Warehouse selection is pending.");
        assignments.push(task.answer);
        return { warehouse: task.answer };
      },
    },
  });
  const wrapped = {
    introspect: runtime.introspect,
    execute: async request => {
      const outcome = await runtime.execute(request);
      if (request.verbId === "warehouse.request" && outcome.ok) outbox.enqueueReceipt(outcome.receipt);
      return outcome;
    },
  };
  const options = { id: "order-001", document, runtime: wrapped, actor: worker,
                    context: { tenantId: scope.tenantId }, authorize: async () => true };
  return {
    tasks, outbox,
    async advance() {
      const task = tasks.get({ ...scope, actor: worker });
      if (task?.status === "pending") return { status: "waiting_for_human" };
      return checkpoints.run(task ? options : { ...options, maxNewActions: 1 });
    },
    close() { outbox.close(); checkpoints.close(); tasks.close(); },
  };
}

let app;
try {
  app = open();
  assert.deepEqual(await app.advance(), { status: "paused", completedActions: 1 });
  assert.deepEqual(await app.advance(), { status: "waiting_for_human" });
  assert.deepEqual(assignments, []);
  app.close(); app = null;

  app = open();
  await app.outbox.drain();
  await app.outbox.drain();
  assert.equal(delivered.length, 1);
  assert.equal(delivered[0].notification.verbId, "warehouse.request");
  assert.equal(delivered[0].notification.kind, "execution.ok");
  assert.equal(JSON.stringify(delivered).includes("Which warehouse"), false);
  assert.deepEqual(await app.advance(), { status: "waiting_for_human" });
  assert.equal(app.tasks.respond({ ...scope, actor: assignee, answer: "west" }).changed, true);
  assert.equal(app.tasks.respond({ ...scope, actor: assignee, answer: "west" }).changed, false);
  app.close(); app = null;

  app = open();
  const final = await app.advance();
  assert.equal(final.status, "finished");
  assert.equal(final.report.status, "ok");
  assert.deepEqual(final.report.outputs.assignment, { warehouse: "west" });
  assert.deepEqual(await app.advance(), final);
  assert.equal(requests, 1);
  assert.deepEqual(assignments, ["west"]);
  await app.outbox.drain();
  assert.equal(delivered.length, 1);
  console.log("Paused for warehouse selection, delivered one notification, and resumed once with the human answer.");
} finally {
  app?.close();
  rmSync(root, { recursive: true, force: true });
}
