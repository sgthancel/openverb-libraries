const scopes = new Set(["global", "tenant", "actor", "tenant-actor"]);
const nonempty = (value) => typeof value === "string" && value.trim() !== "";
const positive = (value) => Number.isSafeInteger(value) && value > 0;

function normalizeRule(rule) {
  if (!rule || !nonempty(rule.id) || !scopes.has(rule.scope) ||
      !positive(rule.limit) || !positive(rule.windowMs) ||
      (rule.verbIds !== undefined && (!Array.isArray(rule.verbIds) ||
        !rule.verbIds.length || !rule.verbIds.every(nonempty)))) {
    throw new TypeError("Each rate rule requires an ID, scope, positive limit and window, and optional verb IDs.");
  }
  return { id: rule.id, scope: rule.scope, limit: rule.limit, windowMs: rule.windowMs,
    verbIds: rule.verbIds === undefined ? null : new Set(rule.verbIds) };
}

function bucketKey(rule, actor, context) {
  const parts = [rule.id];
  if (rule.scope === "tenant" || rule.scope === "tenant-actor") {
    if (!nonempty(context?.tenantId)) throw new TypeError("Tenant quota requires an authenticated tenant ID.");
    parts.push(context.tenantId);
  }
  if (rule.scope === "actor" || rule.scope === "tenant-actor") {
    if (!nonempty(actor?.id) || !nonempty(actor?.type)) throw new TypeError("Actor quota requires an authenticated actor.");
    parts.push(actor.type, actor.id);
  }
  return JSON.stringify(parts);
}

/** Synchronous, bounded, single-process fixed-window quotas. */
export class RateLimiter {
  #rules;
  #buckets = new Map();
  #clock;
  #lastTime = 0;
  #maxBuckets;

  constructor({ rules, clock = Date.now, maxBuckets = 100_000 }) {
    if (!Array.isArray(rules) || !rules.length || typeof clock !== "function" || !positive(maxBuckets)) {
      throw new TypeError("Supply rate rules, a clock, and a positive bucket capacity.");
    }
    this.#rules = rules.map(normalizeRule);
    if (new Set(this.#rules.map((rule) => rule.id)).size !== rules.length) {
      throw new TypeError("Rate rule IDs must be unique.");
    }
    this.#clock = clock;
    this.#maxBuckets = maxBuckets;
  }

  #now() {
    const now = this.#clock();
    if (!Number.isSafeInteger(now) || now < 0) throw new TypeError("Clock must return epoch milliseconds.");
    this.#lastTime = Math.max(now, this.#lastTime);
    return this.#lastTime;
  }

  /** Consume one unit across every matching rule, or consume none. */
  consume({ verb, actor, context }) {
    if (!nonempty(verb?.id)) throw new TypeError("Expected an OpenVerb definition.");
    const now = this.#now();
    const candidates = [];
    for (const rule of this.#rules) {
      if (rule.verbIds && !rule.verbIds.has(verb.id)) continue;
      const key = bucketKey(rule, actor, context);
      const resetAt = now - now % rule.windowMs + rule.windowMs;
      if (!Number.isSafeInteger(resetAt)) throw new RangeError("Quota reset time exceeds safe integer range.");
      const existing = this.#buckets.get(key);
      const used = existing && existing.resetAt > now ? existing.used : 0;
      candidates.push({ key, rule, used, resetAt });
    }

    const exhausted = candidates.filter(({ used, rule }) => used >= rule.limit);
    if (exhausted.length) {
      return { allowed: false, code: "RATE_LIMIT_EXCEEDED",
        retryAfterMs: Math.max(...exhausted.map(({ resetAt }) => resetAt - now)),
        ruleIds: exhausted.map(({ rule }) => rule.id) };
    }

    const additional = candidates.filter(({ key }) => !this.#buckets.has(key)).length;
    if (this.#buckets.size + additional > this.#maxBuckets) {
      for (const [key, bucket] of this.#buckets) {
        if (bucket.resetAt <= now) this.#buckets.delete(key);
      }
      const needed = candidates.filter(({ key }) => !this.#buckets.has(key)).length;
      if (this.#buckets.size + needed > this.#maxBuckets) {
        return { allowed: false, code: "RATE_LIMIT_CAPACITY", retryAfterMs: null, ruleIds: [] };
      }
    }

    for (const { key, used, resetAt } of candidates) {
      this.#buckets.set(key, { used: used + 1, resetAt });
    }
    return { allowed: true, limits: candidates.map(({ rule, used, resetAt }) => ({
      ruleId: rule.id, remaining: rule.limit - used - 1, resetAt,
    })) };
  }
}

/** Add quota enforcement after an existing OpenVerb policy authorizes an action. */
export function createRateLimitPolicy({ policy, limiter }) {
  if (typeof policy !== "function" || !(limiter instanceof RateLimiter)) {
    throw new TypeError("Supply an OpenVerb policy and RateLimiter.");
  }
  return async (verb, actor, context) => {
    const decision = await policy(verb, actor, context);
    if (decision?.decision === "deny") return decision;
    if (decision?.decision !== "allow" || !Array.isArray(decision.reasons)) {
      throw new Error("Invalid decision from the host policy.");
    }
    const quota = limiter.consume({ verb, actor, context });
    if (!quota.allowed) {
      const message = quota.retryAfterMs === null
        ? "Rate limit capacity reached."
        : "Action quota exceeded. Retry after " + quota.retryAfterMs + " ms.";
      return { decision: "deny", code: quota.code, reasons: [quota.code], message };
    }
    return { ...decision, reasons: [...decision.reasons, "rate_limit_allowed"] };
  };
}
