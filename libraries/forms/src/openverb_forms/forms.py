"""Host-selected structured forms validated through the OpenVerb executor."""

import json
from copy import deepcopy
from os import link, name
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from jsonschema import Draft202012Validator
from referencing import Registry
from openverb import create_executor, load_library

from . import load_manifest


def json_snapshot(value):
    """Copy JSON data without accepting non-JSON Python types."""
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings.")
        return {key: json_snapshot(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_snapshot(item) for item in value]
    if value is None or type(value) in (str, int, bool, float):
        json.dumps(value, allow_nan=False)
        return value
    raise ValueError("Expected JSON data.")


class FormSession:
    """Validate and collect submissions for one host-defined form."""

    def __init__(self, form_id, schema, destination=None):
        if not isinstance(form_id, str) or not form_id.strip():
            raise ValueError("Expected a nonempty form identifier.")
        if not isinstance(schema, dict):
            raise ValueError("Expected a JSON Schema object.")
        self._form_id = form_id
        self._schema = json_snapshot(schema)
        if self._schema.get("$schema", "https://json-schema.org/draft/2020-12/schema") != "https://json-schema.org/draft/2020-12/schema":
            raise ValueError("Expected JSON Schema Draft 2020-12.")
        Draft202012Validator.check_schema(self._schema)
        self._validator = Draft202012Validator(self._schema, registry=Registry())
        self._destination = Path(destination).absolute() if destination is not None else None
        if self._destination is not None and self._destination.suffix.lower() != ".json":
            raise ValueError("Choose a JSON output path.")
        self._submissions = {}
        self._lock = Lock()
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "form.describe": self._describe,
            "form.validate": self._validate,
            "form.submit": self._submit,
            "form.list_submissions": self._list,
            "form.export_submissions": self._export,
        }.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @staticmethod
    def _wrap(verb, handler):
        def run(params):
            return {"verb": verb, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _describe(self):
        return {"form_id": self._form_id, "schema": deepcopy(self._schema)}

    def _issues(self, submission):
        return [
            {"path": list(error.absolute_path), "keyword": error.validator}
            for error in self._validator.iter_errors(submission)
        ]

    def _validate(self, submission):
        if not isinstance(submission, dict):
            raise ValueError("Expected a submission object.")
        issues = self._issues(json_snapshot(submission))
        return {"valid": not issues, "issues": issues}

    def _submit(self, submission, submission_id):
        if not isinstance(submission_id, str) or not submission_id.strip():
            raise ValueError("Expected a nonempty submission identifier.")
        if not isinstance(submission, dict):
            raise ValueError("Expected a submission object.")
        record = json_snapshot(submission)
        if self._issues(record):
            raise ValueError("Invalid submission. Use form.validate for issue locations.")
        with self._lock:
            created = submission_id not in self._submissions
            if created:
                self._submissions[submission_id] = record
            elif json.dumps(self._submissions[submission_id], sort_keys=True) != json.dumps(record, sort_keys=True):
                raise ValueError("Submission identifier already belongs to a different record.")
            return {"submission_id": submission_id, "created": created, "count": len(self._submissions)}

    def _list(self):
        with self._lock:
            return {"submission_ids": list(self._submissions), "count": len(self._submissions)}

    def _export(self):
        if self._destination is None:
            raise ValueError("The host must select a JSON output path.")
        with self._lock:
            records = [{"submission_id": key, "submission": value} for key, value in self._submissions.items()]
        with NamedTemporaryFile(dir=self._destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with temporary.open("w", encoding="utf-8") as stream:
                json.dump({"form_id": self._form_id, "submissions": records}, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            if name == "nt":
                temporary.rename(self._destination)
            else:
                link(temporary, self._destination)
        finally:
            temporary.unlink(missing_ok=True)
        return {"output": self._destination.name, "count": len(records)}
