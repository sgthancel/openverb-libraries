# OpenVerb Tabular

Profile and validate a host-selected UTF-8 delimited dataset using the published Python OpenVerb executor. The session snapshots the file in memory, keeping the original text values and column order.

```python
from openverb_tabular.csv import TabularSession

session = TabularSession("data.csv", "validated.zip")
schema = {
    "id": {"type": "integer", "required": True},
    "amount": {"type": "number", "required": False},
}
result = session.execute({"verb": "table.validate", "params": {"schema": schema}})
```

| Verb | Behavior |
| --- | --- |
| `table.profile` | Return row counts, malformed row counts, per-column blank and distinct counts, and matching types. |
| `table.validate` | Classify rows using column rules and report the first 100 rejected records' row numbers and issues. |
| `table.export_validated` | Write a new ZIP containing `accepted.csv` and `rejected.csv`. |

Use a nonempty schema mapping column names to a type and required flag. Supported types are string, integer, finite decimal number, boolean (true/false, case insensitive), and ISO date (YYYY-MM-DD). Optional blank fields pass. Whitespace-only fields count as blank and other values are checked exactly as written. Rows with inconsistent widths are rejected. Invalid CSV syntax or duplicate headers prevent opening a session.

Record numbers start at one after the header and count CSV records, including multiline records. The rejected report includes the original field values as a JSON array and structured issue codes. Accepted records keep their original strings, including leading zeroes. Exports use comma-separated UTF-8 CSV regardless of the input delimiter. Values may contain spreadsheet formulas or other untrusted data, so configure spreadsheet imports to treat values as text when appropriate.

Pass `delimiter="\t"` for TSV, or use a semicolon or pipe. The host chooses a new ZIP output path. Existing files are preserved.

## Node.js package

Install with `npm install @openverb/tabular` on Node.js 22 or newer.

```js
import { TabularSession } from "@openverb/tabular";

const table = new TabularSession("sku,amount\r\n001,12.50\r\n");
const schema = {
  sku: { type: "string", required: true },
  amount: { type: "number", required: true },
};
console.log(table.profile(), table.validate(schema));
const { zip } = table.exportValidated(schema);
```

The Node session accepts UTF-8 bytes or text and returns ZIP bytes for the host to save or pass through Artifacts. The ZIP contains `accepted.csv` and `rejected.csv`. The tested contract matches Python's profiles, row validation, and decoded archive contents. The Node API is in-memory and does not write a destination file.

Run the parity demo with published Dashboards, Artifacts, and Python Tabular installed. Set `OPENVERB_PYTHON` to the Python environment containing Tabular if necessary.

```sh
npm install @openverb/tabular @openverb/dashboards@0.1.0 @openverb/artifacts@0.1.0
python -m pip install openverb-tabular==0.1.1 openverb==0.2.0
node node_modules/@openverb/tabular/examples/parity/demo.mjs
```
