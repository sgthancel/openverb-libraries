# OpenVerb Artifact Bundle

Export the files in an Artifact Manifest as ZIP bytes. A reviewer can open the archive with an ordinary ZIP tool and use `manifest.json` to find files by name, media type, and optional receipt provenance.

```js
import { createArtifactBundle } from "@openverb/artifact-bundle";
const zip = await createArtifactBundle({ manifest, store });
```

The host provides an authorized Artifacts store and chooses whom to share the ZIP with. Bundle checks the declared total before reading, then verifies every file's length and checksum. The default payload limit is 16 MiB and can be raised to 64 MiB. Archive paths derive from validated names, with a fixed extension for supported media types and `.bin` otherwise. The index contains no local paths or storage IDs. The ZIP includes raw file contents, including any sensitive values the source artifacts contain.

The example packages a real Workflow Evidence summary and CSV. It removes the demo's temporary artifact store and then opens both files using only the ZIP.

```sh
npm install @openverb/artifact-bundle @openverb/artifacts@0.1.0 @openverb/workflow-evidence@0.1.0 @openverb/receipt-store@0.1.0 @openverb/workflows@0.1.0
node node_modules/@openverb/artifact-bundle/examples/evidence-zip.mjs
```
