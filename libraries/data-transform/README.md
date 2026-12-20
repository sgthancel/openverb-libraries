# OpenVerb Data Transform

Apply a reusable ordered transformation plan to a host-selected UTF-8 CSV or TSV dataset through the published Python OpenVerb executor.

```python
from openverb_data_transform.csv import DataTransformSession

session = DataTransformSession("source.csv", "cleaned.csv")
operations = [
    {"op": "normalize", "columns": ["name"], "mode": "trim"},
    {"op": "filter", "column": "name", "operator": "not_blank"},
    {"op": "deduplicate", "columns": ["id"]},
]
preview = session.execute({
    "verb": "data.transform_preview",
    "params": {"operations": operations, "limit": 20},
})
```

| Operation | Parameters and behavior |
| --- | --- |
| select | `columns`, ordered selection of existing columns. |
| rename | `mapping`, existing names mapped to unique output names. |
| normalize | `columns`, `mode`, optional `format` for dates. |
| replace | `columns`, `values`, exact string-to-string replacements. |
| filter | `column`, `operator`, `value` for nonblank comparisons. |
| deduplicate | `columns`, composite key, retaining first occurrence. |
| sort | `columns`, `descending` boolean, stable lexical sort. |

Normalization modes are trim, lower, upper, casefold, collapse_whitespace, integer, decimal, boolean, and date. Integer and decimal normalization is explicit and preserves precision; decimals may use scientific notation. Boolean normalization accepts true/false, yes/no, and 1/0, case-insensitively. Dates default to canonical ISO dates, or use an explicit Python strptime format such as `%m/%d/%Y`. Numeric, boolean and date normalization trims surrounding whitespace and preserves blanks as empty strings. Invalid values stop the plan with the record and column identified.

Filter operators are equals, not_equals, contains, starts_with, is_blank and not_blank. All comparisons are exact case-sensitive strings except whitespace detection for blank operators. Every operation uses the output of the preceding operation.

| Verb | Behavior |
| --- | --- |
| `data.transform_preview` | Return columns, record count, operation counts and a bounded sample of 0–100 rows. |
| `data.transform_export` | Write the full transformed dataset to a new host-selected CSV or TSV. |

The session snapshots input data and preserves original text values unless an explicit transformation changes them. Malformed records and duplicate headers prevent opening the session. Previews do not write files, and exports preserve existing files. The host can select comma, tab, semicolon or pipe input delimiters; the output is CSV or TSV according to its extension. Exported values may contain spreadsheet formulas or other untrusted text.

Requires Python 3.11 or newer and the published OpenVerb Python core.

```sh
python -m pip install openverb-data-transform
```
