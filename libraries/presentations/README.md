# OpenVerb Presentations

OpenVerb actions for inspecting and filling PowerPoint templates.

Create a `PresentationSession(source, destination)` with host-selected PPTX paths. Its three verbs run through the packaged Python OpenVerb executor.

| Verb | What it does |
| --- | --- |
| `slide.list` | Lists slide IDs, one-based positions, and titles. |
| `deck.inspect_template` | Lists placeholder keys found in the deck. |
| `deck.fill_template` | Fills placeholders and returns the new filename, replacement counts, and unresolved keys. |

Use placeholders such as `{{period}}` and `{{revenue}}` in slide text and visible table cells. Values can be single-line strings or finite numbers. Replacements keep the formatting of the run that starts the placeholder, including when a placeholder spans several adjacent runs. Charts, speaker notes, masters, and hyperlink text are outside this pilot's scope. Unresolved placeholders remain visible in the new deck. Export preserves the source and refuses to overwrite an existing destination.

```sh
python -m pip install ./libraries/presentations
python libraries/presentations/examples/demo.py
```
