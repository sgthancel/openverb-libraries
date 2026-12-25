# OpenVerb Receipt Export

Export up to 1,000 selected receipts as a CSV for operations reviews and spreadsheet imports.

```js
import { exportReceiptsCsv } from "@openverb/receipt-export";

const csv = exportReceiptsCsv(receiptStore.list({ tenantId: "shop", limit: 100 }));
```

The CSV includes execution ID, verb ID and version, timestamp, status, and duration. Actor and tenant IDs require an explicit `includeIdentities: true` option. The exporter only reads designated receipt fields. The host authorizes the selection and decides who can access the resulting CSV. Text cells are quoted and formula-like prefixes are escaped. Import identifier columns as text where exact spreadsheet display matters.

The demo runs an allowed read and a denied update with Workflows, saves their receipts in Receipt Store, and hands off the CSV through Artifacts.

```sh
npm install @openverb/receipt-export @openverb/receipt-store@0.1.0 @openverb/workflows@0.1.0 @openverb/artifacts@0.1.0
node node_modules/@openverb/receipt-export/examples/receipt-csv.mjs
```
