# OpenVerb Spreadsheets

OpenVerb actions for reading and updating local Excel workbooks.

The verb manifest is in `src/openverb_spreadsheets/verbs.json`.

The reference adapter uses `openverb` to dispatch actions and `openpyxl` to read and write local .xlsx files.

| Verb | Inputs | Successful result data |
|---|---|---|
| `workbook.list_sheets` | None | `sheets` |
| `sheet.read_range` | `sheet`, `range` | `sheet`, `range`, `values` |
| `sheet.preview_update` | `sheet`, `range`, `values` | `preview_id`, `sheet`, `changes` |
| `sheet.apply_update` | `preview_id` | `preview_id`, `output`, `sheet`, `changes` |

The host constructs `WorkbookSession(source, destination)` with paths it has selected. The destination's parent directory must exist and be writable. On platforms other than Windows, the filesystem must support hard links. An approval-required action returns `needs_confirmation`. After reviewing the changes, trusted host code passes `approved_preview_id` as a separate keyword argument to `execute`. Keep that argument out of the agent's tool inputs. Invalid parameters, a changed source, and an existing destination return an error. Approved writes return the affected cells and leave the source workbook intact.

Use simple .xlsx workbooks. Formula cells are read as formula text, and writes treat strings as literal cell values. Use JSON null for a blank cell. Previews are scoped to the current session, and each session has one output path. See [openpyxl’s compatibility notes](https://openpyxl.readthedocs.io/en/stable/tutorial.html#loading-from-a-file) before round-tripping workbooks with advanced features.

See [the runnable example](examples/demo.py).
