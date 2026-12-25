# OpenVerb Artifact Manifest

Group up to 100 outputs into one versioned JSON handoff. Choose stable names such as `sales-csv` and `sales-chart` so a consumer can request only the file it needs.

```js
import { createArtifactManifest, readManifestArtifact } from "@openverb/artifact-manifest";

const manifest = createArtifactManifest([
  { name: "sales-csv", reference: csvReference },
  { name: "sales-chart", reference: chartReference },
]);
const csv = await readManifestArtifact(store, manifest, "sales-csv", { mediaType: "text/csv" });
```

References include checksums and optional receipt provenance. The host controls access to the manifest and the original Artifacts store. Share the JSON with a consumer that can access the same store. The store verifies the selected artifact's metadata and bytes on read.

The demo exports a real CSV and chart from Dashboards, stores both outputs using Artifacts, then reopens them by name from the same serialized manifest.

```sh
npm install @openverb/artifact-manifest @openverb/artifacts@0.1.0 @openverb/dashboards@0.1.0
node node_modules/@openverb/artifact-manifest/examples/dashboard-handoff.mjs
```
