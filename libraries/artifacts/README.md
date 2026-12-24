# OpenVerb Artifacts

Pass a small JSON reference between workflow steps while the bytes stay in a host-owned directory. A reference records the media type, byte length, SHA-256 checksum, and optional producing OpenVerb receipt identifiers.

```js
import { ArtifactStore } from "@openverb/artifacts";

const store = new ArtifactStore("./workflow-artifacts");
const reference = await store.put(Buffer.from("product,revenue\nMug,7000\n"), {
  mediaType: "text/csv",
});
const bytes = await store.read(reference);
```

Use the same store directory on both sides of the handoff. The host authorizes access and supplies a successful receipt when provenance is available. The reference can travel over JSON. Read checks the stored metadata and checksum before releasing bytes. Media type and receipt information are supplied by the host. Keep the directory private to the application and use a filesystem that supports hard links. The default per-artifact limit is 16 MiB, configurable up to 64 MiB.

## Real handoff

The packaged example uses Dashboards 0.1.0 to export a CSV, passes only its reference to a reopened store, and gives the verified bytes to Python Tabular 0.1.1. Tabular produces a validated ZIP and the demo checks both row counts and revenue values. Install Dashboards in the same npm project and install `openverb-tabular==0.1.1` and `openverb==0.2.0` in the Python environment. Set `OPENVERB_PYTHON` if that environment does not use the default `python` command.

```sh
node node_modules/@openverb/artifacts/examples/dashboard-to-tabular.mjs
```
