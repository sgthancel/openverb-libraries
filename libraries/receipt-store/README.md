# OpenVerb Receipt Store

Keep a local SQLite history of OpenVerb execution receipts. The store works with the underlying receipt object from any host, including actions invoked through `@openverb/mcp`. It uses Node's built-in SQLite module, which requires Node 22.13 or newer.

```js
import { ReceiptStore } from "@openverb/receipt-store";

const store = new ReceiptStore("receipts.sqlite");
try {
  const result = await runtime.execute(request);
  store.record(result.receipt);
  console.log(store.get(result.receipt.executionId));
  console.log(store.list({ tenantId: "workspace-a", status: "denied", limit: 20 }));
} finally {
  store.close();
}
```

`record` accepts the standard OpenVerb receipt fields. Replaying an identical receipt is safe. A conflicting receipt with the same ID raises an error. The store persists receipt metadata such as actor, verb, tenant, outcome, and duration. It leaves arguments, results, and events out of the database.

`get` returns a receipt or `null`. `list` returns the newest receipts first. Filters can be combined. The default limit is 50 and the maximum is 1,000. The host controls access to the SQLite file and must authorize receipt reads before exposing them to users.

The store runs synchronously. Recording is a separate operation from the action itself. Handle storage errors in your host, and avoid retrying a completed action solely because its receipt could not be saved.

Run the packaged demo after installing `@openverb/mcp@0.1.0`, `@openverb/runtime@2.0.0-beta.3`, and `@modelcontextprotocol/sdk@1.32.2` alongside the store:

```sh
node node_modules/@openverb/receipt-store/examples/demo.mjs
```
