import { createHash, randomUUID } from "node:crypto";
import { DatabaseSync } from "node:sqlite";

const text = (value) => typeof value === "string" && value.trim() !== "";
const kinds = new Set(["execution.ok", "execution.denied", "execution.error",
  "approval.pending", "approval.approved", "approval.denied", "approval.consumed", "approval.expired"]);
const statuses = new Set(["queued", "delivering", "delivered", "failed"]);
const validTime = (value) => typeof value === "string" && Number.isFinite(Date.parse(value)) &&
  new Date(value).toISOString() === value;
const digest = (value) => createHash("sha256").update(JSON.stringify(value)).digest("hex");

function receiptNotification(receipt) {
  if (!receipt || ![receipt.executionId, receipt.verbId, receipt.verbVersion, receipt.actorId, receipt.tenantId].every(text) ||
      !kinds.has("execution." + receipt.status) || !validTime(receipt.timestamp) ||
      !Number.isSafeInteger(receipt.durationMs) || receipt.durationMs < 0) {
    throw new TypeError("Expected an OpenVerb execution receipt.");
  }
  return { kind: "execution." + receipt.status, eventId: receipt.executionId, timestamp: receipt.timestamp,
    tenantId: receipt.tenantId, actorId: receipt.actorId, verbId: receipt.verbId, verbVersion: receipt.verbVersion };
}

function approvalNotification(approval) {
  const kind = "approval." + approval?.status;
  const { verb, request } = approval ?? {};
  const tenantId = request?.context?.tenantId ?? "local";
  const time = approval?.status === "pending" ? approval.createdAt
    : approval?.status === "expired" ? approval.expiresAt
      : approval?.status === "consumed" ? approval.consumedAt : approval?.decision?.decidedAt;
  if (!kinds.has(kind) || ![approval?.id, verb?.id, verb?.version, request?.actor?.id, tenantId].every(text) ||
      request.verbId !== verb.id || !Number.isSafeInteger(time) || time < 0 || time > 8_640_000_000_000_000) {
    throw new TypeError("Expected an OpenVerb approval record.");
  }
  return { kind, eventId: approval.id, timestamp: new Date(time).toISOString(), tenantId,
    actorId: request.actor.id, verbId: verb.id, verbVersion: verb.version };
}

function decode(row) {
  if (!row) return null;
  const { notificationJson, ...metadata } = row;
  return { ...metadata, notification: JSON.parse(notificationJson) };
}

/** Persistent outbox with host-owned channel handlers and tenant-specific routes. */
export class NotificationOutbox {
  #db;
  #routes;
  #channels;
  #active = false;

  constructor({ path, routes, channels }) {
    if (!text(path) || !Array.isArray(routes) || !channels || typeof channels !== "object" || Array.isArray(channels) ||
        Object.values(channels).some((handler) => typeof handler !== "function")) {
      throw new TypeError("Supply a SQLite path, notification routes, and named channel handlers.");
    }
    this.#channels = new Map(Object.entries(channels));
    this.#routes = routes.map((route) => {
      if (!route || ![route.id, route.tenantId, route.channelId].every(text) || !this.#channels.has(route.channelId) ||
          !Array.isArray(route.kinds) || !route.kinds.length || !route.kinds.every((kind) => kinds.has(kind)) ||
          (route.verbId !== undefined && !text(route.verbId))) {
        throw new TypeError("Each route needs a tenant, channel, ID, and supported notification kinds.");
      }
      return { id: route.id, tenantId: route.tenantId, channelId: route.channelId,
        kinds: new Set(route.kinds), verbId: route.verbId };
    });
    if (new Set(this.#routes.map((route) => route.id)).size !== routes.length) throw new TypeError("Duplicate route ID.");
    const db = new DatabaseSync(path);
    try {
      db.exec(`
        PRAGMA busy_timeout = 5000;
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS openverb_notifications (
          id TEXT PRIMARY KEY NOT NULL,
          routeId TEXT NOT NULL,
          channelId TEXT NOT NULL,
          notificationJson TEXT NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('queued','delivering','delivered','failed')),
          attempts INTEGER NOT NULL DEFAULT 0,
          owner TEXT,
          failure TEXT,
          createdAt INTEGER NOT NULL
        ) STRICT;
        CREATE INDEX IF NOT EXISTS openverb_notifications_queue ON openverb_notifications(status, createdAt, id);
      `);
      this.#db = db;
    } catch (error) {
      db.close();
      throw error;
    }
  }

  #transaction(operation) {
    this.#db.exec("BEGIN IMMEDIATE");
    try {
      const result = operation();
      this.#db.exec("COMMIT");
      return result;
    } catch (error) {
      this.#db.exec("ROLLBACK");
      throw error;
    }
  }

  enqueueReceipt(receipt) {
    return this.#enqueue(receiptNotification(receipt));
  }

  enqueueApproval(approval) {
    return this.#enqueue(approvalNotification(approval));
  }

  #enqueue(notification) {
    const routes = this.#routes.filter((route) => route.tenantId === notification.tenantId &&
      route.kinds.has(notification.kind) && (route.verbId === undefined || route.verbId === notification.verbId));
    const encoded = JSON.stringify(notification);
    return this.#transaction(() => routes.map((route) => {
      const family = notification.kind.split(".")[0];
      const eventIdentity = family === "execution" ? family : notification.kind;
      const id = digest([notification.tenantId, route.id, eventIdentity, notification.eventId]);
      const inserted = this.#db.prepare(`
        INSERT INTO openverb_notifications (id,routeId,channelId,notificationJson,status,createdAt)
        VALUES (?,?,?,?,'queued',?) ON CONFLICT(id) DO NOTHING
      `).run(id, route.id, route.channelId, encoded, Date.now());
      if (inserted.changes === 0) {
        const previous = this.#db.prepare("SELECT channelId,notificationJson FROM openverb_notifications WHERE id=?").get(id);
        if (previous.channelId !== route.channelId || previous.notificationJson !== encoded) {
          throw new Error("Notification identity already belongs to a different delivery.");
        }
      }
      return { id, created: inserted.changes === 1 };
    }));
  }

  get(id) {
    if (!text(id)) throw new TypeError("Supply a notification ID.");
    return decode(this.#db.prepare("SELECT * FROM openverb_notifications WHERE id=?").get(id));
  }

  list({ status, limit = 50 } = {}) {
    if ((status !== undefined && !statuses.has(status)) || !Number.isSafeInteger(limit) || limit < 1 || limit > 1000) {
      throw new TypeError("Supply a valid status and limit from 1 to 1000.");
    }
    return this.#db.prepare(`
      SELECT * FROM openverb_notifications WHERE (? IS NULL OR status=?)
      ORDER BY createdAt,id LIMIT ?
    `).all(status ?? null, status ?? null, limit).map(decode);
  }

  #claim(owner) {
    return this.#transaction(() => {
      const row = this.#db.prepare("SELECT * FROM openverb_notifications WHERE status='queued' ORDER BY createdAt,id LIMIT 1").get();
      if (!row) return null;
      this.#db.prepare("UPDATE openverb_notifications SET status='delivering',owner=?,attempts=attempts+1 WHERE id=?").run(owner, row.id);
      return this.get(row.id);
    });
  }

  #finish(id, owner, status, failure) {
    const update = this.#db.prepare(`
      UPDATE openverb_notifications SET status=?,failure=?,owner=NULL WHERE id=? AND owner=? AND status='delivering'
    `).run(status, failure, id, owner);
    if (update.changes !== 1) throw new Error("Notification delivery ownership was lost.");
  }

  async drain({ limit = 50 } = {}) {
    if (this.#active || !Number.isSafeInteger(limit) || limit < 1 || limit > 1000) {
      throw new Error("Drain requires an idle outbox and a limit from 1 to 1000.");
    }
    this.#active = true;
    const owner = randomUUID();
    const deliveries = [];
    try {
      for (let index = 0; index < limit; index++) {
        const delivery = this.#claim(owner);
        if (!delivery) break;
        const handler = this.#channels.get(delivery.channelId);
        let failure = null;
        if (!handler) failure = "CHANNEL_UNAVAILABLE";
        else {
          try {
            await handler({ id: delivery.id, routeId: delivery.routeId, attempt: delivery.attempts,
              notification: delivery.notification });
          } catch {
            failure = "DELIVERY_FAILED";
          }
        }
        this.#finish(delivery.id, owner, failure === null ? "delivered" : "failed", failure);
        deliveries.push(this.get(delivery.id));
      }
      return deliveries;
    } finally {
      this.#active = false;
    }
  }

  /** After verifying that the previous delivery worker has stopped. */
  recoverInterrupted(id, owner) {
    if (!text(id) || !text(owner)) throw new TypeError("Supply the delivery ID and previous owner.");
    this.#finish(id, owner, "failed", "DELIVERY_INTERRUPTED");
    return this.get(id);
  }

  /** Explicit host retry; the channel receives the same stable delivery ID. */
  retry(id) {
    if (!text(id)) throw new TypeError("Supply a notification ID.");
    const result = this.#db.prepare("UPDATE openverb_notifications SET status='queued',failure=NULL WHERE id=? AND status='failed'").run(id);
    if (result.changes !== 1) throw new Error("Notification is not failed.");
    return this.get(id);
  }

  close() {
    if (this.#active) throw new Error("Wait for active notification delivery before closing.");
    this.#db.close();
  }
}

/** Queue execution notifications from an ordinary runtime receipt hook. */
export function createNotificationReceiptHook({ outbox, onError }) {
  if (!(outbox instanceof NotificationOutbox) || typeof onError !== "function") {
    throw new TypeError("Provide an outbox and an error reporting callback.");
  }
  return async (receipt) => {
    try {
      outbox.enqueueReceipt(receipt);
    } catch (error) {
      try {
        await onError(error);
      } catch {
        // Failure reporting must not change the runtime's outcome.
      }
    }
  };
}
