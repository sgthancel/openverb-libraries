"""Exercise installed library demo operations through an actual MCP client/server session."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import runpy
import subprocess
import sys
from threading import Lock, local

from mcp.shared.memory import create_connected_server_and_client_session
from openverb import ApprovalStore, create_runtime, validate_action
from openverb.runtime import runtime_definitions
from openverb_mcp import create_openverb_mcp_server


ROOT = Path(__file__).resolve().parents[1]
ACTOR = {"id": "compatibility-client", "type": "service"}
CONTEXT = {"tenantId": "compatibility-fixture"}


def audit_demo(slug):
    import openverb

    original = openverb.create_executor
    declared, covered, receipts = set(), set(), set()
    lock = Lock()

    def audited(library):
        executor = original(library)
        if slug == "orders" and not any(name.startswith("orders.") for name in runtime_definitions(library)[0]):
            return executor
        original_execute = executor.execute
        state = local()
        approvals = ApprovalStore(authorize_reviewer=lambda **_: True)

        def dispatch(action):
            result = original_execute(action)
            state.raw = result
            return result

        runtime = create_runtime(library, executor=dispatch, approvals=approvals,
                                 policy=lambda *_: {"decision": "allow", "reasons": ["test_fixture"]})
        definitions = {verb["id"]: verb for verb in runtime.introspect()}
        ids = list(definitions)
        with lock:
            declared.update(ids)

        def resolve_approval(request):
            definition = definitions[request["verbId"]]
            if definition.get("requires_confirmation") or definition.get("destructive"):
                # Fixture host approval only. The original demo has already passed
                # any adapter-specific confirmation before calling its executor.
                approval = runtime.request_approval(request)
                approvals.decide(approval["id"], reviewer={"id": "test-reviewer", "type": "user"}, decision="approve")
                return approval["id"]
            return None

        async def call(action):
            server = create_openverb_mcp_server(runtime=runtime, allowed_verb_ids=ids,
                                               actor=ACTOR, context=CONTEXT, approval_resolver=resolve_approval)
            async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
                listed = await client.list_tools()
                assert {tool.name for tool in listed.tools} == set(ids)
                return await client.call_tool(action["verb"], action.get("params", {}))

        def execute(action):
            # Existing negative validation cases retain the legacy error shape.
            # MCP-side invalid input is covered separately by protocol tests.
            if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
                return original_execute(action)
            verb = action["verb"]
            if not validate_action(action, executor.get_verb(verb))["valid"]:
                return original_execute(action)
            state.raw = None
            response = asyncio.run(call(action))
            payload = response.structuredContent
            raw = state.raw
            assert raw is not None, (slug, verb, payload)
            assert payload and payload["receiptId"], (slug, verb, payload)
            with lock:
                assert payload["receiptId"] not in receipts
                receipts.add(payload["receiptId"])
                if raw.get("status") == "success":
                    assert not response.isError and payload["status"] == "ok", (slug, verb, payload)
                    assert payload["result"] == raw["data"], (slug, verb, payload)
                    covered.add(verb)
                else:
                    assert response.isError, (slug, verb, payload)
            return raw

        executor.execute = execute
        return executor

    openverb.create_executor = audited
    demo = ROOT / "libraries" / slug / "examples" / "demo.py"
    sys.argv = [str(demo)]
    try:
        runpy.run_path(str(demo), run_name="__main__")
    finally:
        openverb.create_executor = original
    assert declared and covered == declared, (slug, sorted(declared - covered))
    print(f"MCP coverage: {len(covered)} verbs; {len(receipts)} unique receipts.")


def run_one(slug):
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--demo", slug],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return slug, result.returncode, result.stdout + result.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if args.demo:
        audit_demo(args.demo)
        return
    libraries = sorted(path.name for path in (ROOT / "libraries").iterdir() if (path / "pyproject.toml").exists())
    failures = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for slug, code, output in pool.map(run_one, libraries):
            print(f"[{'PASS' if code == 0 else 'FAIL'}] {slug}\n{output}", flush=True)
            if code:
                failures.append(slug)
    print(f"{len(libraries) - len(failures)}/{len(libraries)} MCP compatibility demos passed.")
    if failures:
        raise SystemExit("Failed: " + ", ".join(failures))


if __name__ == "__main__":
    main()
