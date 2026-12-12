"""Check shared library conventions before building a package."""

import argparse
import json
from pathlib import Path
import re
import tomllib


ROOT = Path(__file__).resolve().parents[1]


def check(library, release):
    project = tomllib.loads((library / "pyproject.toml").read_text())["project"]
    module = project["name"].replace("-", "_")
    location = library / "src" / module / "verbs.json"
    manifest = json.loads(location.read_text(encoding="utf-8"))
    expected_namespace = "openverb." + library.name.replace("-", "_")
    if manifest["namespace"] != expected_namespace or manifest["version"] != project["version"]:
        raise ValueError("namespace or version does not match package metadata")

    verbs = manifest["verbs"]
    if not isinstance(verbs, list) or (release and not verbs):
        raise ValueError("a releasable manifest needs a nonempty verbs list")
    names = set()
    for verb in verbs:
        name = verb["name"]
        if not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", name) or name in names:
            raise ValueError(f"invalid or duplicate verb name: {name}")
        names.add(name)
        for field in ("description", "category"):
            if not isinstance(verb[field], str) or not verb[field].strip():
                raise ValueError(f"{name} requires a nonempty {field}")
        for param, definition in verb["params"].items():
            if not definition["type"] or type(definition["required"]) is not bool:
                raise ValueError(f"{name}: invalid parameter definition for {param}")
    print(f"{library.name}: {len(verbs)} verbs" if verbs else f"{library.name}: draft")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", choices=sorted(p.name for p in (ROOT / "libraries").iterdir()))
    args = parser.parse_args()
    libraries = sorted((ROOT / "libraries").iterdir())
    for library in libraries:
        if library.is_dir():
            try:
                check(library, release=library.name == args.release)
            except (KeyError, TypeError, ValueError) as exc:
                parser.exit(1, f"{library.name}: {exc}\n")


if __name__ == "__main__":
    main()
