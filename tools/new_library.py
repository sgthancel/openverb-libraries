"""Create a draft domain library and independently buildable Python package."""

import argparse
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug", help="lowercase, hyphen-separated library name")
    parser.add_argument("--description", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", args.slug):
        parser.error("use a lowercase, hyphen-separated slug")

    library = ROOT / "libraries" / args.slug
    if library.exists():
        parser.error(f"library already exists: {library}")

    module = "openverb_" + args.slug.replace("-", "_")
    source = library / "src" / module
    source.mkdir(parents=True)
    manifest = {
        "namespace": "openverb." + args.slug.replace("-", "_"),
        "version": "0.1.0",
        "description": args.description,
        "verbs": [],
    }
    (source / "verbs.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (source / "__init__.py").write_text(
        '"""Access the canonical verb manifest."""\n\n'
        'import json\n'
        'from importlib.resources import files\n\n\n'
        'def load_manifest():\n'
        '    return json.loads(files(__package__).joinpath("verbs.json").read_text(encoding="utf-8"))\n'
    )
    (library / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools>=69", "wheel"]\n'
        'build-backend = "setuptools.build_meta"\n\n'
        '[project]\n'
        f'name = "openverb-{args.slug}"\nversion = "0.1.0"\n'
        'requires-python = ">=3.11"\nreadme = "README.md"\n\n'
        '[tool.setuptools.package-data]\n'
        f'{module} = ["verbs.json"]\n'
    )
    (library / "README.md").write_text(
        f'# OpenVerb {args.slug.replace("-", " ").title()}\n\n'
        f'{args.description}\n\n'
        f'The draft manifest is in `src/{module}/verbs.json`. '
        'Define action inputs and results, then add a working adapter, '
        'a runnable example, and tests before release.\n'
    )
    print(library.relative_to(ROOT))


if __name__ == "__main__":
    main()
