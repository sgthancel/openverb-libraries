# OpenVerb Artifact Diff

Compare two version 1 artifact manifests by name to see which outputs were added, removed, or changed. Use it to identify which files need review after a workflow runs again.

```js
import { compareArtifactManifests } from "@openverb/artifact-diff";
const { changes } = compareArtifactManifests(previousManifest, nextManifest);
```

The comparison checks checksums, byte lengths and media types. Creation order, storage IDs and receipt IDs do not count as changes. Changed entries retain both references so the host can open either version. This is a comparison of manifest metadata. Use Artifacts to verify the bytes when opening a referenced file.

The demo uses Dashboards to produce two CSVs per run, stores them through Artifacts, then compares the serialized manifests. The revenue CSV changes while the record-count CSV stays identical.

```sh
npm install @openverb/artifact-diff @openverb/artifact-manifest@0.1.0 @openverb/artifacts@0.1.0 @openverb/dashboards@0.1.0
node node_modules/@openverb/artifact-diff/examples/dashboard-diff.mjs
```
