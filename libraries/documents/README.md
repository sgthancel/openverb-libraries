# OpenVerb Documents

Inspect and fill local Word templates through the Python OpenVerb executor. Create a `TemplateSession(source, destination)` with paths selected by the host, then dispatch `template.inspect` to list keys and `template.fill` with a `values` object mapping keys to strings.

Write placeholders as `{{project_name}}` in body paragraphs or table cells, including nested tables. Keys are case-sensitive and use ASCII letters, digits, and underscores, with a letter or underscore first. The adapter handles placeholders split across adjacent plain-text runs and uses the opening run's formatting for the replacement. Headers, footers, hyperlinks, and text boxes are outside this pilot's scope.

The fill action reports replacement counts and unresolved keys. It leaves unresolved placeholders in the output and writes to a new file without overwriting the source or an existing destination.

From the workspace root:

```sh
python -m pip install ./libraries/documents
python libraries/documents/examples/demo.py
```
