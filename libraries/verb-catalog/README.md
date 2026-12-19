# OpenVerb Verb Catalog

Search and inspect host-supplied OpenVerb verb definitions across packages, applications, and runtime instances. Supports the JavaScript runtime's definitions and Python library manifests, preserving their original contracts.

```js
import { createVerbCatalog } from "@openverb/verb-catalog";
import { loadDiagramVerbs } from "@openverb/diagrams";

const catalog = createVerbCatalog({
  sources: [{ id: "@openverb/diagrams", manifest: loadDiagramVerbs() }],
});
const { entries } = catalog.search({ query: "export", visibility: "public" });
const { source, id, version } = entries[0];
const entry = catalog.describe({ source, id, version });
console.log(entry.definition);
```

Each source has a unique host-selected ID and a manifest: an array of runtime verb definitions, a single runtime definition, or a Python library manifest containing a namespace, version, and verbs. This also accepts an existing runtime's `introspect()` array. The catalog stores a snapshot and returns detached copies of results.

Search is case-insensitive across IDs, source names, descriptions, categories, and effects. All query terms must match. Exact optional filters include `source`, `format` (runtime or python), `visibility` (public, internal, admin or unspecified), `category`, and `effect`. Pagination uses `limit` (1–100, default 50) and `offset` (default 0), in source and manifest order. Results include the total before pagination. A verb is uniquely identified by source, ID, and version. Identical IDs from different libraries remain distinguishable. Python manifests generally do not declare runtime visibility or effects; those fields are returned as null.

Use `createVerbCatalogRuntime({ sources, policy, onReceipt, onEvent })` to expose these read-only operations through the published OpenVerb runtime:

| Verb | Behavior |
| --- | --- |
| `catalog.list_sources` | List supplied sources and definition counts. |
| `catalog.search` | Search and filter verb metadata. |
| `catalog.describe` | Retrieve the original definition by source, ID, and version, or null if absent. |

The host supplies the permitted sources and policy. All supplied metadata, including explicitly supplied internal definitions, may be returned to authorized catalog callers. The catalog does not discover remote packages automatically, execute discovered verbs, convert Python contracts to JavaScript schemas, or assert that a handler is installed. Use the original package runtime for execution.

Install with `npm install @openverb/verb-catalog`. The example additionally uses `@openverb/diagrams@0.1.0`.
