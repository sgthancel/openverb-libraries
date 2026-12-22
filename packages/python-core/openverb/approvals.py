"""Host-owned expiring, exact, single-use human approvals."""

from hashlib import sha256
import json
from threading import Lock
from time import time_ns
from uuid import uuid4

from .runtime import compile_schema, deny, request_snapshot, text
from .validation import json_copy


def fingerprint(verb, request):
    return sha256(json.dumps({"verb": verb, "request": request}, sort_keys=True,
                             separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


class ApprovalStore:
    """In-memory approval store; supply a durable provider for multiple processes."""

    def __init__(self, *, authorize_reviewer, default_ttl_ms=300_000, clock=None):
        if not callable(authorize_reviewer) or (clock is not None and not callable(clock)):
            raise TypeError("Supply reviewer authorization and an optional clock.")
        if type(default_ttl_ms) is not int or default_ttl_ms <= 0:
            raise ValueError("Approval TTL must be positive integer milliseconds.")
        self._authorize = authorize_reviewer
        self._ttl = default_ttl_ms
        self._clock = clock if clock is not None else lambda: time_ns() // 1_000_000
        self._records = {}
        self._lock = Lock()
        self._last_time = 0

    def _now(self):
        now = self._clock()
        if type(now) is not int or now < 0:
            raise ValueError("Clock must return nonnegative epoch milliseconds.")
        self._last_time = max(now, self._last_time)
        return self._last_time

    @staticmethod
    def _refresh(record, now):
        if record["status"] in ("pending", "approved") and now >= record["expiresAt"]:
            record["status"] = "expired"
        return record

    def request(self, *, verb, request, ttl_ms=None):
        definition = json_copy(verb)
        reviewed = request_snapshot(request)
        if not isinstance(definition, dict) or definition.get("id") != reviewed["verbId"] or not text(definition.get("version")):
            raise ValueError("Approval must bind a matching versioned verb definition.")
        error = next(compile_schema(definition["inputSchema"]).iter_errors(reviewed["args"]), None)
        if error:
            raise ValueError("Invalid approval input: " + error.message)
        ttl = self._ttl if ttl_ms is None else ttl_ms
        if type(ttl) is not int or ttl <= 0:
            raise ValueError("Approval TTL must be positive integer milliseconds.")
        with self._lock:
            now = self._now()
            record = {"id": str(uuid4()), "status": "pending", "createdAt": now, "expiresAt": now + ttl,
                      "fingerprint": fingerprint(definition, reviewed), "verb": definition, "request": reviewed,
                      "decision": None, "consumedAt": None}
            self._records[record["id"]] = record
            return json_copy(record)

    def get(self, approval_id):
        with self._lock:
            record = self._records.get(approval_id)
            return json_copy(self._refresh(record, self._now())) if record is not None else None

    def decide(self, approval_id, *, reviewer, decision, reason=""):
        reviewer = json_copy(reviewer)
        if (not isinstance(reviewer, dict) or reviewer.get("type") != "user" or not text(reviewer.get("id"))
                or decision not in ("approve", "deny") or not isinstance(reason, str)):
            raise ValueError("Supply a human reviewer, decision, and optional reason.")
        with self._lock:
            record = self._records.get(approval_id)
            if record is None or self._refresh(record, self._now())["status"] != "pending":
                raise ValueError("Approval is not pending.")
            review = json_copy(record)
        if self._authorize(reviewer=json_copy(reviewer), approval=review, decision=decision) is not True:
            raise ValueError("Reviewer is not authorized for this approval.")
        with self._lock:
            now = self._now()
            if self._refresh(record, now)["status"] != "pending":
                raise ValueError("Approval is no longer pending.")
            record["status"] = "approved" if decision == "approve" else "denied"
            record["decision"] = {"reviewer": reviewer, "decision": decision, "reason": reason, "decidedAt": now}
            return json_copy(record)

    def consume(self, approval_id, *, verb, request):
        if not text(approval_id):
            return deny("APPROVAL_REQUIRED", "An exact human approval is required.")
        reviewed = request_snapshot(request)
        definition = json_copy(verb)
        with self._lock:
            record = self._records.get(approval_id)
            if record is None:
                return deny("APPROVAL_UNKNOWN", "Approval ID was not found.")
            if record["fingerprint"] != fingerprint(definition, reviewed):
                return deny("APPROVAL_MISMATCH", "Approval belongs to a different execution request.")
            now = self._now()
            status = self._refresh(record, now)["status"]
            if status != "approved":
                return deny("APPROVAL_" + status.upper(), "Approval is " + status + ".")
            record["status"] = "consumed"
            record["consumedAt"] = now
            return {"decision": "allow", "reasons": ["approval_consumed"]}
