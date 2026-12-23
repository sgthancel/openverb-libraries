"""Access the canonical Product Catalog verb manifest."""

import json
from importlib.resources import files


def load_manifest():
    return json.loads(files(__package__).joinpath("verbs.json").read_text(encoding="utf-8"))
