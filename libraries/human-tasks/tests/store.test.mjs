import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { HumanTaskStore } from "@openverb/human-tasks";

const request = { tenantId: "shop", id: "task", actor: { id: "service", type: "service" },
                  assigneeId: "alex", prompt: "Select a location.", choices: ["east", "west"] };
const respond = { tenantId: request.tenantId, id: request.id, actor: { id: "alex", type: "user" }, answer: "east" };

test("persists a response and makes exact retries idempotent", () => {
  const directory = mkdtempSync(join(tmpdir(), "human-task-test-"));
  const path = join(directory, "tasks.sqlite");
  const first = new HumanTaskStore(path, { authorize: () => true });
  const second = new HumanTaskStore(path, { authorize: () => true });
  try {
    assert.equal(first.request(request).task.status, "pending");
    assert.equal(second.request(request).created, false);
    assert.throws(() => first.request({ ...request, prompt: "Different" }), /different request/);
    assert.equal(second.respond(respond).task.status, "completed");
    assert.equal(first.respond(respond).changed, false);
    assert.equal(first.get(respond).answer, "east");
    assert.throws(() => second.respond({ ...respond, answer: "west" }), /different answer/);
    assert.equal(first.get({ ...respond, tenantId: "other" }), null);
  } finally {
    first.close(); second.close();
    rmSync(directory, { recursive: true, force: true });
  }
});

test("requires host authorization, the assigned human, and a listed choice", () => {
  const store = new HumanTaskStore(":memory:", { authorize: ({ actor }) => actor.id !== "denied" });
  try {
    store.request(request);
    assert.throws(() => store.get({ ...respond, actor: { id: "denied" } }), /denied/);
    assert.throws(() => store.respond({ ...respond, actor: { id: "other", type: "user" } }), /assignee/);
    assert.throws(() => store.respond({ ...respond, actor: { id: "alex", type: "service" } }), /human actor/);
    assert.throws(() => store.respond({ ...respond, answer: "unknown" }), /listed choice/);
    assert.equal(store.get(respond).status, "pending");
  } finally {
    store.close();
  }
});
