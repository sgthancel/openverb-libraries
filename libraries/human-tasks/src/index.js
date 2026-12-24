import { DatabaseSync } from "node:sqlite";

function text(value, field, max = 256) {
  if (typeof value !== "string" || !value.trim() || value.length > max) {
    throw new TypeError("Invalid " + field);
  }
  return value;
}

function record(row) {
  if (!row) return null;
  const { choices, ...fields } = row;
  return { ...fields, choices: JSON.parse(choices), status: fields.answer === null ? "pending" : "completed" };
}

/** Store one immutable choice per tenant-scoped task. Actors come from the host. */
export class HumanTaskStore {
  #db;
  #authorize;

  constructor(path, { authorize } = {}) {
    if (typeof authorize !== "function") throw new TypeError("Provide a synchronous host authorizer.");
    this.#authorize = authorize;
    this.#db = new DatabaseSync(text(path, "database path", 32767));
    try {
      this.#db.exec(`
        PRAGMA busy_timeout = 5000;
        CREATE TABLE IF NOT EXISTS openverb_human_tasks (
          tenantId TEXT NOT NULL, id TEXT NOT NULL, assigneeId TEXT NOT NULL,
          prompt TEXT NOT NULL, choices TEXT NOT NULL, answer TEXT,
          createdAt TEXT NOT NULL, completedAt TEXT,
          PRIMARY KEY (tenantId, id)
        );
      `);
    } catch (error) {
      this.#db.close();
      throw error;
    }
  }

  #access(operation, { tenantId, id, actor }) {
    text(tenantId, "tenant ID");
    text(id, "task ID");
    text(actor?.id, "actor ID");
    if (this.#authorize({ operation, tenantId, id, actor }) !== true) {
      throw new Error("Task access denied.");
    }
  }

  #find(tenantId, id) {
    return this.#db.prepare("SELECT * FROM openverb_human_tasks WHERE tenantId=? AND id=?").get(tenantId, id);
  }

  request({ tenantId, id, actor, assigneeId, prompt, choices }) {
    this.#access("request", { tenantId, id, actor });
    text(assigneeId, "assignee ID");
    text(prompt, "prompt", 4000);
    if (!Array.isArray(choices) || choices.length < 2 || choices.length > 50) {
      throw new TypeError("Provide two to fifty choices.");
    }
    const values = Array.from(choices, choice => text(choice, "choice"));
    if (new Set(values).size !== values.length) throw new TypeError("Choices must be unique.");
    const serialized = JSON.stringify(values);
    const result = this.#db.prepare(`
      INSERT INTO openverb_human_tasks (tenantId,id,assigneeId,prompt,choices,createdAt)
      VALUES (?,?,?,?,?,?) ON CONFLICT(tenantId,id) DO NOTHING
    `).run(tenantId, id, assigneeId, prompt, serialized, new Date().toISOString());
    const row = this.#find(tenantId, id);
    if (row.assigneeId !== assigneeId || row.prompt !== prompt || row.choices !== serialized) {
      throw new Error("Task ID already belongs to a different request.");
    }
    return { task: record(row), created: result.changes === 1 };
  }

  get({ tenantId, id, actor }) {
    this.#access("read", { tenantId, id, actor });
    return record(this.#find(tenantId, id));
  }

  respond({ tenantId, id, actor, answer }) {
    this.#access("respond", { tenantId, id, actor });
    if (actor.type !== "user") throw new Error("A human actor must submit the response.");
    const row = this.#find(tenantId, id);
    if (!row || row.assigneeId !== actor.id) throw new Error("Task is unavailable to this assignee.");
    if (!JSON.parse(row.choices).includes(answer)) throw new TypeError("Answer must match a listed choice.");
    const result = this.#db.prepare(`
      UPDATE openverb_human_tasks SET answer=?, completedAt=?
      WHERE tenantId=? AND id=? AND answer IS NULL
    `).run(answer, new Date().toISOString(), tenantId, id);
    const task = record(this.#find(tenantId, id));
    if (task.answer !== answer) throw new Error("Task already has a different answer.");
    return { task, changed: result.changes === 1 };
  }

  close() {
    this.#db.close();
  }
}
