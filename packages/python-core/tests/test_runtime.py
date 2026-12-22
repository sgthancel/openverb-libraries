import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import UUID

from openverb import ApprovalStore, create_executor, create_runtime, load_core_library, validate_action


LIBRARY = {"namespace": "test", "version": "0.1.0", "verbs": [
    {"name": "record.read", "description": "Read a record.", "params": {
        "value": {"type": "array<object>", "required": True}, "count": {"type": "number"},
    }, "returns": {"value": {"type": "array<object>"}}, "effects": []},
    {"name": "record.write", "description": "Write a record.", "params": {
        "value": {"type": "string", "required": True},
    }, "returns": {"value": {"type": "string"}}, "effects": ["record.write"],
    "requires_confirmation": True},
]}


def allow(*_args):
    return {"decision": "allow", "reasons": ["permitted"]}


def request(verb="record.write", args=None, actor=None, tenant="test"):
    return {"verbId": verb, "args": {"value": "one"} if args is None else args,
            "actor": actor or {"id": "alice", "type": "user"}, "context": {"tenantId": tenant}}


def legacy_handler(name):
    return lambda params: {"verb": name, "status": "success", "data": {"value": params["value"]}}


class RuntimeTests(unittest.TestCase):
    def test_legacy_api_and_types(self):
        executor = create_executor(LIBRARY)
        executor.register("record.read", legacy_handler("record.read"))
        action = {"verb": "record.read", "params": {"value": [{"id": 1}], "count": 1.5}}
        self.assertEqual(executor.execute(action), {"verb": "record.read", "status": "success", "data": {"value": [{"id": 1}]}})
        self.assertEqual(executor.get_verbs(), ["record.read", "record.write"])
        self.assertTrue(load_core_library()["verbs"])
        for params in ({}, {"value": [1]}, {"value": [], "count": True}, {"value": [], "count": float("nan")},
                       {"value": [], "extra": 1}, {"value": {"id": 1}}, {"value": [], "count": None}):
            self.assertEqual(executor.execute({"verb": "record.read", "params": params})["status"], "error")
        self.assertEqual(executor.execute({"verb": "record.read", "params": []})["status"], "error")
        self.assertEqual(executor.execute(None)["status"], "error")
        self.assertEqual(validate_action({"verb": "record.read", "params": {}}, LIBRARY["verbs"][0]),
                         {"valid": False, "error": "Missing required param: value"})

    def test_runtime_receipts_policy_and_validation(self):
        receipts, events, calls = [], [], []
        runtime = create_runtime(LIBRARY, policy=allow, on_receipt=receipts.append, on_event=events.append)
        runtime.register("record.read", lambda params: (calls.append(params), legacy_handler("record.read")(params))[1])
        first = runtime.execute(request("record.read", {"value": []}))
        self.assertTrue(first["ok"])
        self.assertEqual(first["result"], {"value": []})
        second = runtime.execute(request("record.read", {"value": [], "unknown": "x"}))
        self.assertFalse(second["ok"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(receipts), 2)
        self.assertNotEqual(first["receipt"]["executionId"], second["receipt"]["executionId"])
        for response in (first, second):
            receipt = response["receipt"]
            self.assertEqual(set(receipt), {"executionId", "verbId", "verbVersion", "timestamp", "actorId",
                                           "tenantId", "status", "durationMs"})
            UUID(receipt["executionId"])
            self.assertTrue(receipt["timestamp"].endswith("Z"))
            datetime.fromisoformat(receipt["timestamp"].replace("Z", "+00:00"))
            self.assertGreaterEqual(receipt["durationMs"], 0)
            self.assertTrue(all(event["executionId"] == receipt["executionId"] for event in response["events"]))
        self.assertEqual(first["receipt"]["status"], "ok")
        self.assertEqual(second["receipt"]["status"], "error")
        self.assertEqual([event["type"] for event in events], ["policy.allowed", "handler.error"])
        default = create_runtime(LIBRARY)
        default.register("record.read", legacy_handler("record.read"))
        self.assertEqual(default.execute(request("record.read", {"value": []}))["reason"]["code"], "POLICY_REQUIRED")

    def test_approval_exact_and_single_use(self):
        clock = [1000]
        store = ApprovalStore(authorize_reviewer=lambda **options: options["reviewer"]["id"] == "manager",
                              clock=lambda: clock[0], default_ttl_ms=20)
        runtime = create_runtime(LIBRARY, policy=allow, approvals=store)
        runtime.register("record.write", legacy_handler("record.write"))
        self.assertEqual(runtime.execute(request())["reason"]["code"], "APPROVAL_REQUIRED")
        pending = runtime.request_approval(request())
        self.assertEqual(runtime.execute(request(), approval_id=pending["id"])["reason"]["code"], "APPROVAL_PENDING")
        with self.assertRaises(ValueError):
            store.decide(pending["id"], reviewer={"id": "other", "type": "user"}, decision="approve")
        store.decide(pending["id"], reviewer={"id": "manager", "type": "user"}, decision="approve")
        self.assertEqual(runtime.execute(request(args={"value": "changed"}), approval_id=pending["id"])["reason"]["code"],
                         "APPROVAL_MISMATCH")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: runtime.execute(request(), approval_id=pending["id"]), range(2)))
        self.assertEqual(sum(result["ok"] for result in results), 1)
        self.assertEqual(store.get(pending["id"])["status"], "consumed")
        expired = runtime.request_approval(request())
        clock[0] += 20
        self.assertEqual(runtime.execute(request(), approval_id=expired["id"])["reason"]["code"], "APPROVAL_EXPIRED")

    def test_output_failure_and_observers(self):
        hook_errors = []

        def bad_hook(_):
            raise RuntimeError("observer unavailable")

        runtime = create_runtime(LIBRARY, policy=allow, on_receipt=bad_hook, on_hook_error=hook_errors.append)
        runtime.register("record.read", lambda _: {"verb": "record.read", "status": "success", "data": {"value": 5}})
        result = runtime.execute(request("record.read", {"value": []}))
        self.assertEqual(result["receipt"]["status"], "error")
        self.assertIn("Output schema", result["error"])
        self.assertEqual(len(hook_errors), 1)
        self.assertEqual([event["type"] for event in result["events"]], ["policy.allowed", "handler.error"])
        runtime.register("record.read", legacy_handler("record.read"))
        self.assertTrue(runtime.execute(request("record.read", {"value": []}))["ok"])

    def test_bound_executor_preserves_adapter_confirmation(self):
        calls = []
        library = {"namespace": "test", "version": "0.1.0", "verbs": [LIBRARY["verbs"][0]]}

        def session_execute(action):
            calls.append(action)
            return {"verb": action["verb"], "status": "needs_confirmation", "data": {"preview_id": "preview"}}

        runtime = create_runtime(library, policy=allow, executor=session_execute)
        result = runtime.execute(request("record.read", {"value": []}))
        self.assertEqual(result["reason"]["code"], "APPROVAL_REQUIRED")
        self.assertEqual(result["receipt"]["status"], "denied")
        self.assertEqual([event["type"] for event in result["events"]], ["policy.denied"])
        self.assertEqual(len(calls), 1)
        with self.assertRaises(ValueError):
            runtime.register("record.read", legacy_handler("record.read"))


if __name__ == "__main__":
    unittest.main()
