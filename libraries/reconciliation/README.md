# OpenVerb Reconciliation

Compare two host-selected CSV or TSV datasets using exact composite keys, with the published Python OpenVerb executor. Useful for inventory, transactions, migrations, imports, and general record comparison.

```python
from openverb_reconciliation.csv import ReconciliationSession

session = ReconciliationSession("source.csv", "target.csv", "report.json")
params = {
    "keys": {"id": "reference"},
    "fields": {"amount": "total", "status": "state"},
}
result = session.execute({"verb": "reconciliation.compare", "params": params})
```

| Verb | Behavior |
| --- | --- |
| `reconciliation.compare` | Return all reconciliation groups, counts, and field differences. |
| `reconciliation.export` | Write the same report to a new JSON file selected by the host. |

Both inputs are immutable in-memory snapshots. Provide a nonempty mapping of left key columns to right key columns and a mapping of comparison fields (empty for key-only reconciliation). Keys and values are compared as exact strings, preserving leading zeroes, case, whitespace and numeric formatting. Blank or whitespace-only key components are reported as missing keys. Duplicate keys on either side are reported as ambiguous, without selecting an arbitrary match. Unique keys are classified as matched, different, left-only or right-only. Counts refer to key groups, except missing keys which count individual records. Record numbers start at one after the header and count CSV records, including multiline records.

Each group includes its key (null for missing keys), both sets of record numbers, and any selected field differences. Invalid CSV syntax, duplicate headers, and inconsistent row widths prevent opening a session. The host may set independent delimiters with `left_delimiter` and `right_delimiter` (comma, tab, semicolon or pipe). Existing output files are preserved. Reports can contain sensitive source values and should be handled accordingly.

```sh
python -m pip install openverb-reconciliation
```
