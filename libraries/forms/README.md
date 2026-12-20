# OpenVerb Forms

Define a reusable form with JSON Schema, validate submissions, collect accepted records, and export them to JSON using OpenVerb.

## Install

```sh
pip install openverb-forms
```

## Usage

```python
from openverb_forms.forms import FormSession

session = FormSession("registration", {
    "type": "object",
    "properties": {"name": {"type": "string", "minLength": 1}},
    "required": ["name"],
    "additionalProperties": False,
}, destination="submissions.json")

result = session.execute({
    "verb": "form.submit",
    "params": {"submission_id": "registration-1", "submission": {"name": "Alice"}},
})
print(result)
session.execute({"verb": "form.export_submissions"})
```

| Verb | Behavior |
| --- | --- |
| `form.describe` | Return the form identifier and schema. |
| `form.validate` | Check a submission and return issue paths and keywords. |
| `form.submit` | Validate and store a record under a stable caller-provided ID. |
| `form.list_submissions` | List accepted submission IDs and count. |
| `form.export_submissions` | Export accepted records to a new host-selected JSON file. |

The session uses JSON Schema Draft 2020-12 with local references. The standard format annotation is informational. Remote schemas are not fetched. Submission identifiers support retries with identical records; conflicting records are rejected. Submissions are held in memory until exported, and exports do not overwrite existing files. The host selects the schema and output path and is responsible for authentication and access control.

Run the installed-package demo with `python examples/demo.py`.
