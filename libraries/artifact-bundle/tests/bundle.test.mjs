import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { unzipSync } from "fflate";
import { createArtifactManifest } from "@openverb/artifact-manifest";
import { createArtifactBundle } from "@openverb/artifact-bundle";

const bytes = Buffer.from("csv");
const sha256 = createHash("sha256").update(bytes).digest("hex");
const reference = { id: "69e10914-002d-4eb2-960f-662aef6cfa7a", mediaType: "text/csv",
                    byteLength: bytes.length, sha256, origin: { receiptId: "run-1", verbId: "view.export" } };
const manifest = createArtifactManifest([{ name: "con", reference }]);

test("packages bytes and provenance using portable paths", async () => {
  const zip = await createArtifactBundle({ manifest, store: { read: async ref => {
    assert.deepEqual(ref, reference);
    return bytes;
  } } });
  const files = unzipSync(zip);
  const index = JSON.parse(Buffer.from(files["manifest.json"]));
  assert.deepEqual(index.entries[0], {
    name: "con", path: "files/artifact-con.csv", mediaType: "text/csv",
    byteLength: 3, sha256, origin: reference.origin,
  });
  assert.deepEqual(Buffer.from(files[index.entries[0].path]), bytes);
});

test("enforces total size and validates bytes before creating a ZIP", async () => {
  await assert.rejects(createArtifactBundle({ manifest, maxBytes: 2,
    store: { read: () => assert.fail("Should check the size before reading") },
  }), /exceeds/);
  await assert.rejects(createArtifactBundle({ manifest, store: { read: async () => Buffer.from("bad") } }), /checksum/);
  const invalid = { version: 1, entries: [{ name: "../escape", reference }] };
  await assert.rejects(createArtifactBundle({ manifest: invalid }), /unique lowercase/);
});
