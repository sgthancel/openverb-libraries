"""Governed execution using the shared OpenVerb runtime response format."""

from datetime import datetime, timezone
from time import monotonic
from uuid import uuid4

from jsonschema import Draft202012Validator
from jsonschema.validators import validator_for
from referencing import Registry

from .validation import json_copy, legacy_schema


def text(value):
    return isinstance(value, str) and bool(value.strip())


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def deny(code, message):
    return {"decision": "deny", "reasons": [code], "code": code, "message": message}


def decision_value(value):
    decision = json_copy(value)
    if not isinstance(decision, dict) or decision.get("decision") not in ("allow", "deny"):
        raise ValueError("Policy and approval hooks must return an allow or deny decision.")
    reasons = decision.get("reasons")
    if not isinstance(reasons, list) or not all(isinstance(reason, str) for reason in reasons):
        raise ValueError("Policy decisions require a string reasons array.")
    if decision["decision"] == "deny" and not (text(decision.get("code")) and text(decision.get("message"))):
        raise ValueError("Denied decisions require a code and message.")
    return decision


def request_snapshot(request):
    """Validate and snapshot a host-supplied runtime request."""
    if not isinstance(request, dict) or not text(request.get("verbId")) or "args" not in request:
        raise ValueError("Expected a request with a verb ID and arguments.")
    if set(request) - {"verbId", "args", "actor", "context"}:
        raise ValueError("Unexpected execution request fields.")
    actor, context = request.get("actor"), request.get("context", {})
    if not isinstance(actor, dict) or not text(actor.get("id")) or actor.get("type") not in ("user", "ai", "service", "system"):
        raise ValueError("Expected a host-authenticated actor.")
    if "roles" in actor and (not isinstance(actor["roles"], list) or not all(text(role) for role in actor["roles"])):
        raise ValueError("Actor roles must be nonempty strings.")
    if not isinstance(context, dict) or ("tenantId" in context and not text(context["tenantId"])):
        raise ValueError("Expected a context object with a valid optional tenant ID.")
    return json_copy({"verbId": request["verbId"], "args": request["args"], "actor": actor, "context": context})


def compile_schema(schema):
    if not isinstance(schema, (dict, bool)):
        raise ValueError("Expected a JSON Schema.")
    cls = validator_for(schema, default=Draft202012Validator)
    cls.check_schema(schema)
    # Runtime schemas can use local references but cannot fetch external resources.
    return cls(schema, registry=Registry())


def runtime_definitions(library):
    """Normalize legacy definitions for interoperable runtime introspection."""
    library = json_copy(library)
    if not isinstance(library, dict) or not isinstance(library.get("verbs"), list):
        raise ValueError("Supply a verb library with a verbs array.")
    definitions, legacy_ids = {}, set()
    for verb in library["verbs"]:
        if not isinstance(verb, dict):
            raise ValueError("Invalid verb definition.")
        if "name" in verb:
            verb_id = verb["name"]
            returns = verb.get("returns")
            definition = {
                "id": verb_id, "version": verb.get("version", library.get("version", "0.1.0")),
                "summary": verb.get("description", verb_id),
                "inputSchema": legacy_schema(verb.get("params")),
                "outputSchema": legacy_schema(returns, output=True) if returns else {},
                "effects": verb.get("effects", ["legacy.unspecified"]),
                "visibility": verb.get("visibility", "public"),
                "handler": verb_id,
            }
            for flag in ("requires_confirmation", "destructive"):
                if flag in verb:
                    definition[flag] = verb[flag]
            legacy_ids.add(verb_id)
        else:
            definition = verb
            verb_id = definition.get("id")
        if (not text(verb_id) or verb_id in definitions or not text(definition.get("version"))
                or not text(definition.get("summary")) or not text(definition.get("handler"))
                or definition.get("visibility") not in ("public", "internal", "admin")
                or not isinstance(definition.get("effects"), list)
                or not all(text(effect) for effect in definition["effects"])):
            raise ValueError("Invalid or duplicate runtime verb definition.")
        for flag in ("requires_confirmation", "destructive"):
            if flag in definition and type(definition[flag]) is not bool:
                raise ValueError(f"Expected boolean {flag}.")
        definitions[verb_id] = definition
    return definitions, legacy_ids


class Runtime:
    """Governed execution with an independent receipt and event stream for every call."""

    def __init__(self, library, *, policy=None, approvals=None, requires_approval=None,
                 on_receipt=None, on_event=None, on_hook_error=None, executor=None):
        self._definitions, self._legacy_ids = runtime_definitions(library)
        self._inputs = {key: compile_schema(verb["inputSchema"]) for key, verb in self._definitions.items()}
        self._outputs = {key: compile_schema(verb["outputSchema"]) for key, verb in self._definitions.items()}
        for hook in (policy, requires_approval, on_receipt, on_event, on_hook_error, executor):
            if hook is not None and not callable(hook):
                raise TypeError("Execution hooks must be callable.")
        if approvals is not None and not (callable(approvals) or callable(getattr(approvals, "consume", None))):
            raise TypeError("Approval provider must be callable or implement consume.")
        self._policy = policy
        self._approvals = approvals
        self._requires_approval = requires_approval
        self._on_receipt = on_receipt
        self._on_event = on_event
        self._on_hook_error = on_hook_error
        self._executor = executor
        self._handlers = {}

    def introspect(self):
        return json_copy(list(self._definitions.values()))

    def register(self, verb_id, handler):
        if verb_id not in self._definitions or not callable(handler):
            raise ValueError("Register a callable for a declared verb.")
        if self._executor is not None:
            raise ValueError("A bound executor owns handler dispatch.")
        self._handlers[verb_id] = handler

    def request_approval(self, request, *, ttl_ms=None):
        request = request_snapshot(request)
        definition = self._definitions.get(request["verbId"])
        if definition is None or not callable(getattr(self._approvals, "request", None)):
            raise ValueError("Supply a declared verb and an approval store.")
        options = {} if ttl_ms is None else {"ttl_ms": ttl_ms}
        return self._approvals.request(verb=json_copy(definition), request=request, **options)

    def _notify(self, callback, value):
        if callback is None:
            return
        try:
            callback(json_copy(value))
        except Exception as error:
            if self._on_hook_error:
                try:
                    self._on_hook_error(error)
                except Exception:
                    pass

    def _approval_decision(self, definition, request, approval_id):
        required = definition.get("requires_confirmation", False) or definition.get("destructive", False)
        if self._requires_approval is not None:
            extra = self._requires_approval(json_copy(definition), json_copy(request))
            if type(extra) is not bool:
                raise ValueError("Approval predicate must return a boolean.")
            required = required or extra
        if not required:
            return None
        if not text(approval_id) or self._approvals is None:
            return deny("APPROVAL_REQUIRED", "An exact human approval is required.")
        consume = getattr(self._approvals, "consume", self._approvals)
        return decision_value(consume(approval_id, verb=json_copy(definition), request=json_copy(request)))

    def execute(self, request, *, approval_id=None):
        request = request_snapshot(request)
        started = monotonic()
        execution_id = str(uuid4())
        verb_id = request["verbId"]
        definition = self._definitions.get(verb_id)
        events = []

        def emit(event_type, data):
            events.append({"type": event_type, "timestamp": timestamp(), "executionId": execution_id,
                           "data": json_copy(data)})

        def finish(status, response):
            receipt = {"executionId": execution_id, "verbId": verb_id,
                       "verbVersion": definition["version"] if definition else "0.0.0",
                       "timestamp": timestamp(), "actorId": request["actor"]["id"],
                       "tenantId": request["context"].get("tenantId", "local"), "status": status,
                       "durationMs": max(0, int((monotonic() - started) * 1000))}
            for event in events:
                self._notify(self._on_event, event)
            self._notify(self._on_receipt, receipt)
            return {**response, "receipt": receipt, "events": events}

        def denied(decision):
            emit("policy.denied", {"verbId": verb_id, "decision": decision})
            response = {"ok": False, "denied": True,
                        "reason": {"code": decision["code"], "message": decision["message"]}}
            if "upsell" in decision:
                response["upsell"] = decision["upsell"]
            return finish("denied", response)

        try:
            if definition is None:
                raise ValueError(f"Unknown verb: {verb_id}")
            error = next(self._inputs[verb_id].iter_errors(request["args"]), None)
            if error:
                raise ValueError("Input schema validation failed: " + error.message)
            handler = self._handlers.get(verb_id)
            if self._executor is None and handler is None:
                raise ValueError(f"No handler registered for verb: {verb_id}")
            decision = decision_value(self._policy(json_copy(definition), json_copy(request["actor"]),
                                                  json_copy(request["context"]))) if self._policy else deny(
                "POLICY_REQUIRED", "A host execution policy is required."
            )
            if decision["decision"] == "deny":
                return denied(decision)
            approval = self._approval_decision(definition, request, approval_id)
            if approval is not None:
                if approval["decision"] == "deny":
                    return denied(approval)
                decision["reasons"] += approval["reasons"]
            emit("policy.allowed", {"verbId": verb_id, "decision": decision})
            if self._executor is not None:
                raw = self._executor({"verb": verb_id, "params": json_copy(request["args"])})
            else:
                raw = handler(json_copy(request["args"]))
            if verb_id in self._legacy_ids or self._executor is not None:
                if not isinstance(raw, dict) or raw.get("verb") != verb_id:
                    raise ValueError("Legacy handler returned an invalid result.")
                if raw.get("status") == "needs_confirmation":
                    events.pop()
                    return denied(deny("APPROVAL_REQUIRED", "The library requires host confirmation."))
                if raw.get("status") != "success":
                    raise ValueError(raw.get("error_message") or "Handler failed.")
                result = raw.get("data")
            else:
                result = raw
            result = json_copy(result)
            error = next(self._outputs[verb_id].iter_errors(result), None)
            if error:
                raise ValueError("Output schema validation failed: " + error.message)
            return finish("ok", {"ok": True, "result": result})
        except Exception as error:
            message = str(error) or type(error).__name__
            emit("handler.error", {"error": message})
            return finish("error", {"ok": False, "error": message})


def create_runtime(library, **options):
    """Create a governed runtime while leaving the legacy executor API intact."""
    return Runtime(library, **options)
