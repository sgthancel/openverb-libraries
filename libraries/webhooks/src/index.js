import { createHash } from "node:crypto";
import { Webhook } from "standardwebhooks";
import { runWorkflow } from "@openverb/workflows";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.trim() !== "";
const isRuntime = (runtime) => typeof runtime?.execute === "function" && typeof runtime?.introspect === "function";
const rejected = (code) => ({ status: "rejected", code });
class InvalidPayload extends Error {}

function normalizeHeaders(headers) {
  if (!object(headers)) throw new TypeError("Expected incoming headers.");
  const entries = typeof headers.entries === "function" ? [...headers.entries()] : Object.entries(headers);
  const normalized = new Map();
  for (const [key, value] of entries) {
    if (value === undefined) continue;
    if (!text(key) || typeof value !== "string" || normalized.has(key.toLowerCase())) {
      throw new TypeError("Expected unique single-value headers.");
    }
    normalized.set(key.toLowerCase(), value);
  }
  return Object.fromEntries(normalized);
}

function bodyBytes(body, maxBytes) {
  const size = typeof body === "string" ? Buffer.byteLength(body) : body instanceof Uint8Array ? body.byteLength : null;
  if (size === null) throw new TypeError("Expected raw request body bytes.");
  if (size > maxBytes) return null;
  return Buffer.from(body);
}

function standardSecret(secret) {
  if (typeof secret !== "string" || !secret.startsWith("whsec_")) throw new TypeError("Expected a Standard Webhooks whsec_ secret.");
  const encoded = secret.slice(6);
  const bytes = Buffer.from(encoded, "base64");
  if (!/^[A-Za-z0-9+/]+={0,2}$/.test(encoded) || bytes.length < 24 || bytes.length > 64 ||
      bytes.toString("base64").replace(/=+$/, "") !== encoded.replace(/=+$/, "")) {
    throw new TypeError("Expected a base64-encoded 24–64 byte Standard Webhooks secret.");
  }
  return new Webhook(secret);
}

/** Verify Standard Webhooks v1 (HMAC) signatures using the official SDK. */
export function createStandardWebhookVerifier({ secrets }) {
  if (!Array.isArray(secrets) || secrets.length === 0) throw new TypeError("Supply at least one endpoint signing secret.");
  const verifiers = secrets.map(standardSecret);
  return ({ body, headers }) => {
    const id = headers["webhook-id"];
    const timestamp = headers["webhook-timestamp"];
    const signature = headers["webhook-signature"];
    if (!text(id) || id !== id.trim() || /[\r\n]/.test(id) ||
        typeof timestamp !== "string" || !/^(0|[1-9]\d*)$/.test(timestamp) ||
        !Number.isSafeInteger(Number(timestamp)) || !text(signature)) {
      throw new Error("Invalid signature headers.");
    }
    const trusted = verifiers.some((verifier) => {
      try {
        verifier.verify(body, { "webhook-id": id, "webhook-timestamp": timestamp, "webhook-signature": signature }, { jsonParse: false });
        return true;
      } catch {
        return false;
      }
    });
    if (!trusted) throw new Error("Invalid webhook signature.");
    try {
      return { id, payload: JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(body)) };
    } catch {
      throw new InvalidPayload("Expected a UTF-8 JSON webhook payload.");
    }
  };
}

/** In-memory atomic delivery claims for a single process. */
export class MemoryWebhookStore {
  #records = new Map();
  #retentionMs;
  #maxEntries;
  #clock;

  constructor({ retentionMs = 86_400_000, maxEntries = 10_000, clock = Date.now } = {}) {
    if (!Number.isSafeInteger(retentionMs) || retentionMs <= 0 ||
        !Number.isSafeInteger(maxEntries) || maxEntries <= 0 || typeof clock !== "function") {
      throw new TypeError("Supply positive delivery retention and capacity.");
    }
    this.#retentionMs = retentionMs;
    this.#maxEntries = maxEntries;
    this.#clock = clock;
  }

  #now() {
    const now = this.#clock();
    if (!Number.isSafeInteger(now) || now < 0 || !Number.isSafeInteger(now + this.#retentionMs)) {
      throw new TypeError("Expected a valid delivery-store clock.");
    }
    return now;
  }

  claim({ routeId, deliveryId, digest }) {
    if (!text(routeId) || !text(deliveryId) || typeof digest !== "string" || !/^[a-f0-9]{64}$/.test(digest)) {
      throw new TypeError("Expected a route, delivery ID, and body digest.");
    }
    const now = this.#now();
    for (const [key, record] of this.#records) {
      if (record.expiresAt !== null && record.expiresAt <= now) this.#records.delete(key);
    }
    const key = JSON.stringify([routeId, deliveryId]);
    const previous = this.#records.get(key);
    if (previous) {
      if (previous.digest !== digest) return { status: "conflict" };
      return { status: "duplicate", previousStatus: previous.outcome, inProgress: previous.expiresAt === null };
    }
    if (this.#records.size >= this.#maxEntries) return { status: "capacity" };
    this.#records.set(key, { digest, outcome: null, expiresAt: null });
    return { status: "claimed" };
  }

  complete({ routeId, deliveryId, digest, outcome }) {
    const record = this.#records.get(JSON.stringify([routeId, deliveryId]));
    if (!record || record.digest !== digest || record.expiresAt !== null) {
      throw new Error("Delivery claim is absent or already completed.");
    }
    if (!["ok", "denied", "blocked", "error"].includes(outcome)) throw new TypeError("Invalid workflow outcome.");
    const expiresAt = this.#now() + this.#retentionMs;
    record.outcome = outcome;
    record.expiresAt = expiresAt;
  }
}

/** Authenticate raw deliveries and route them to host-selected workflow documents. */
export function createWebhookRouter({ routes, deliveryStore = new MemoryWebhookStore(), maxBodyBytes = 1_048_576 }) {
  if (!Array.isArray(routes) || !Number.isSafeInteger(maxBodyBytes) || maxBodyBytes <= 0 ||
      typeof deliveryStore?.claim !== "function" || typeof deliveryStore?.complete !== "function") {
    throw new TypeError("Supply webhook routes, a delivery store, and a positive body limit.");
  }
  const configured = new Map();
  for (const route of routes) {
    if (!object(route) || !text(route.id) || configured.has(route.id) || typeof route.verify !== "function" ||
        !isRuntime(route.runtime) || !(text(route.document) || object(route.document)) ||
        !object(route.actor) || !text(route.actor.id) || !["user", "ai", "service", "system"].includes(route.actor.type) ||
        !object(route.context ?? {}) || !object(route.inputs ?? {}) ||
        !Array.isArray(route.availableLibraries ?? []) || !(route.availableLibraries ?? []).every(text) ||
        (route.mapInputs !== undefined && typeof route.mapInputs !== "function") ||
        (route.onDelivery !== undefined && typeof route.onDelivery !== "function")) {
      throw new TypeError("Each route needs a unique ID, verifier, runtime, document and host identity.");
    }
    configured.set(route.id, {
      runtime: route.runtime, verify: route.verify, mapInputs: route.mapInputs, onDelivery: route.onDelivery,
      workflow: structuredClone({ document: route.document, actor: route.actor, context: route.context ?? {},
        inputs: route.inputs ?? {}, availableLibraries: route.availableLibraries ?? [] }),
    });
  }

  return Object.freeze({
    maxBodyBytes,
    async dispatch({ routeId, headers, body }) {
      const route = configured.get(routeId);
      if (!route) return rejected("UNKNOWN_ROUTE");
      let bytes;
      let normalized;
      try {
        bytes = bodyBytes(body, maxBodyBytes);
        if (!bytes) return rejected("BODY_TOO_LARGE");
        normalized = normalizeHeaders(headers);
      } catch {
        return rejected("INVALID_REQUEST");
      }
      const digest = createHash("sha256").update(bytes).digest("hex");
      let delivery;
      try {
        delivery = await route.verify({ body: Buffer.from(bytes), headers: normalized });
      } catch (error) {
        return rejected(error instanceof InvalidPayload ? "INVALID_PAYLOAD" : "AUTHENTICATION_FAILED");
      }
      if (!object(delivery) || !text(delivery.id) || !Object.hasOwn(delivery, "payload") || delivery.payload === undefined) {
        return rejected("INVALID_DELIVERY");
      }
      const deliveryId = delivery.id;
      let payload;
      try {
        payload = structuredClone(delivery.payload);
      } catch {
        return rejected("INVALID_DELIVERY");
      }
      const identity = { routeId, deliveryId, digest };
      let claim;
      try {
        claim = await deliveryStore.claim(identity);
      } catch {
        return rejected("STORE_UNAVAILABLE");
      }
      if (claim?.status === "conflict") return rejected("DELIVERY_CONFLICT");
      if (claim?.status === "capacity") return rejected("STORE_CAPACITY");
      if (claim?.status === "duplicate") {
        return { status: "duplicate", deliveryId,
          previousStatus: ["ok", "denied", "blocked", "error"].includes(claim.previousStatus) ? claim.previousStatus : null,
          inProgress: claim.inProgress === true };
      }
      if (claim?.status !== "claimed") return rejected("STORE_UNAVAILABLE");

      const result = { status: "processed", deliveryId, workflowStatus: "error", report: null, error: null };
      try {
        const workflow = structuredClone(route.workflow);
        const mapped = route.mapInputs
          ? await route.mapInputs({ payload, deliveryId, routeId })
          : { event: payload, webhook: { id: deliveryId, routeId } };
        if (!object(mapped)) throw new TypeError("Webhook input mapping must return an object.");
        result.report = await runWorkflow({ ...workflow, runtime: route.runtime, inputs: { ...workflow.inputs, ...structuredClone(mapped) } });
        result.workflowStatus = result.report.status;
      } catch (error) {
        result.error = error instanceof Error ? error.message : String(error);
      }
      try {
        await deliveryStore.complete({ ...identity, outcome: result.workflowStatus });
      } catch {
        result.storageError = true;
      }
      try {
        await route.onDelivery?.(structuredClone(result));
      } catch {
        result.notificationError = true;
      }
      return result;
    },
  });
}

const httpStatus = {
  UNKNOWN_ROUTE: 404, BODY_TOO_LARGE: 413, INVALID_REQUEST: 400, AUTHENTICATION_FAILED: 401,
  INVALID_PAYLOAD: 400, INVALID_DELIVERY: 400, DELIVERY_CONFLICT: 409, STORE_UNAVAILABLE: 503, STORE_CAPACITY: 503,
};

/** Adapt one configured route to a standard Fetch API HTTP handler. */
export function createWebhookHandler({ router, routeId }) {
  if (typeof router?.dispatch !== "function" || !Number.isSafeInteger(router.maxBodyBytes) || !text(routeId)) {
    throw new TypeError("Supply a webhook router and host-selected route ID.");
  }
  return async (request) => {
    if (request.method !== "POST") return Response.json({ status: "rejected", code: "METHOD_NOT_ALLOWED" },
      { status: 405, headers: { Allow: "POST" } });
    let reader;
    const chunks = [];
    let size = 0;
    try {
      reader = request.body?.getReader();
      if (reader) {
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          size += value.byteLength;
          if (size > router.maxBodyBytes) {
            await reader.cancel().catch(() => {});
            return Response.json(rejected("BODY_TOO_LARGE"), { status: 413 });
          }
          chunks.push(Buffer.from(value));
        }
      }
    } catch {
      return Response.json(rejected("INVALID_REQUEST"), { status: 400 });
    } finally {
      reader?.releaseLock();
    }
    const result = await router.dispatch({ routeId, headers: request.headers, body: Buffer.concat(chunks, size) });
    if (result.status === "rejected") return Response.json(result, { status: httpStatus[result.code] ?? 400 });
    if (result.status === "duplicate") return Response.json(result, { status: result.inProgress ? 202 : 200 });
    // Acknowledge delivery without exposing workflow data or inviting retry of a partially completed workflow.
    return Response.json({ status: result.status, deliveryId: result.deliveryId, workflowStatus: result.workflowStatus },
      { status: 200 });
  };
}
