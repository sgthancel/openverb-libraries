"""Verify the installed Forms library using a generic registration form."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_forms import load_manifest
from openverb_forms.forms import FormSession


def main():
    schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "minLength": 1},
            "quantity": {"$ref": "#/$defs/quantity"},
            "options": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
        },
        "$defs": {"quantity": {"type": "integer", "minimum": 1}},
        "required": ["name", "quantity"],
        "additionalProperties": False,
    }
    with TemporaryDirectory() as folder:
        output = Path(folder) / "submissions.json"
        session = FormSession("registration", schema, output)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            assert session.execute({"verb": verb, "params": params})["status"] == "error"

        description = execute("form.describe")
        assert description["schema"] == schema
        description["schema"].clear()
        schema.clear()
        record = {"name": "Alice", "quantity": 2, "options": ["email"]}
        assert execute("form.validate", submission=record)["valid"]
        invalid = {"name": "", "quantity": True}
        validation = execute("form.validate", submission=invalid)
        assert not validation["valid"] and len(validation["issues"]) == 2
        error("form.submit", submission=invalid, submission_id="bad")
        error("form.submit", submission={"name": "Alice", "quantity": float("nan")}, submission_id="nan")
        assert execute("form.list_submissions")["count"] == 0
        assert execute("form.submit", submission=record, submission_id="one")["created"]
        assert not execute("form.submit", submission=record, submission_id="one")["created"]
        error("form.submit", submission={**record, "quantity": 3}, submission_id="one")
        record["options"].append("changed")
        assert execute("form.submit", submission={"name": "Bob", "quantity": 1}, submission_id="two")["count"] == 2
        assert execute("form.list_submissions")["submission_ids"] == ["one", "two"]
        assert execute("form.export_submissions")["count"] == 2
        saved = json.loads(output.read_text(encoding="utf-8"))
        assert saved["submissions"][0]["submission"]["options"] == ["email"]
        previous = output.read_bytes()
        error("form.export_submissions")
        assert output.read_bytes() == previous
        external = FormSession("external", {"$ref": "https://example.invalid/schema"})
        assert external.execute({"verb": "form.validate", "params": {"submission": {}}})["status"] == "error"
    print("Forms installed-package demo passed.")


if __name__ == "__main__":
    main()
