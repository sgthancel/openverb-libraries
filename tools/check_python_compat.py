"""Run installed Python library demos and audit successful handler result schemas."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import importlib.metadata
from pathlib import Path
import runpy
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def audit_demo(slug, native=False):
    import openverb
    from openverb.runtime import compile_schema, runtime_definitions
    from openverb.validation import json_copy

    original = openverb.create_executor
    issues = set()
    covered = set()
    declared = set()

    def audited(library):
        executor = original(library)
        definitions, _ = runtime_definitions(library)
        if slug == "orders" and not any(name.startswith("orders.") for name in definitions):
            return executor
        declared.update(definitions)
        validators = {name: compile_schema(verb["outputSchema"]) for name, verb in definitions.items()}
        execute = executor.execute

        def run(action):
            result = execute(action)
            if isinstance(result, dict) and result.get("status") == "success":
                verb = result["verb"]
                covered.add(verb)
                try:
                    data = json_copy(result.get("data"))
                    for error in validators[verb].iter_errors(data):
                        path = ".".join(str(part) for part in error.absolute_path) or "<root>"
                        issues.add(f"{verb}: {path}: {error.message}")
                except (TypeError, ValueError) as error:
                    issues.add(f"{verb}: {error}")
            return result

        executor.execute = run
        return executor

    openverb.create_executor = audited
    demo = ROOT / "libraries" / slug / "examples" / "demo.py"
    sys.argv = [str(demo)] + (["--native"] if native else [])
    try:
        runpy.run_path(str(demo), run_name="__main__")
    finally:
        openverb.create_executor = original
        print(f"Successful verb coverage: {len(covered)}")
        for verb in sorted(declared - covered):
            issues.add(f"{verb}: no successful execution in the installed demo")
        for issue in sorted(issues):
            print("SCHEMA MISMATCH:", issue)
    if issues:
        raise SystemExit(1)


def run_one(slug):
    command = [sys.executable, str(Path(__file__).resolve()), "--demo", slug]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return slug, result.returncode, result.stdout + result.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", help="Run one installed demo with schema auditing.")
    parser.add_argument("--native", action="store_true", help="Also run native desktop checks for a single demo.")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("libraries", nargs="*", help="Specific libraries to check; omit for all.")
    args = parser.parse_args()
    if args.demo:
        audit_demo(args.demo, args.native)
        return
    libraries = args.libraries or sorted(p.name for p in (ROOT / "libraries").iterdir()
                                         if (p / "pyproject.toml").exists())
    print("Core version:", importlib.metadata.version("openverb"), flush=True)
    failures = Counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for slug, exit_code, output in pool.map(run_one, libraries):
            print(f"[{'PASS' if exit_code == 0 else 'FAIL'}] {slug}", flush=True)
            print(output, end="", flush=True)
            if exit_code:
                failures[slug] += 1
    print(f"{len(libraries) - len(failures)}/{len(libraries)} library demos passed.", flush=True)
    if failures:
        print("Failed:", ", ".join(failures), flush=True)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
