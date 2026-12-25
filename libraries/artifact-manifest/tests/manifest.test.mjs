import assert from "node:assert/strict";
import test from "node:test";
import { createArtifactManifest, readManifestArtifact } from "@openverb/artifact-manifest";

const reference = { id: "69e10914-002d-4eb2-960f-662aef6cfa7a", mediaType: "text/csv",
                    byteLength: 20, sha256: "0".repeat(64) };
const entry = { name: "sales-data", reference };

test("copies portable metadata and resolves only the selected artifact", async () => {
  const manifest = createArtifactManifest([entry, { ...entry, name: "alternate" }]);
  assert.deepEqual(manifest.entries[0], entry);
  assert.notEqual(manifest.entries[0].reference, reference);
  const received = JSON.parse(JSON.stringify(manifest));
  const bytes = await readManifestArtifact({ read: ref => {
    assert.deepEqual(ref, reference);
    return Buffer.from("fixture");
  } }, received, entry.name, { mediaType: "text/csv" });
  assert.equal(bytes.toString(), "fixture");
});

test("rejects duplicate names, invalid references and wrong media before reading", async () => {
  assert.throws(() => createArtifactManifest([entry, entry]), /unique/);
  assert.throws(() => createArtifactManifest([{ ...entry, reference: { ...reference, id: "../other" } }]), /reference/);
  const store = { read: () => assert.fail("Read should not run.") };
  const manifest = createArtifactManifest([entry]);
  await assert.rejects(readManifestArtifact(store, manifest, entry.name, { mediaType: "text/html" }), /media type/);
  await assert.rejects(readManifestArtifact(store, manifest, "missing"), /Unknown/);
  await assert.rejects(readManifestArtifact(store, { ...manifest, version: 2 }, entry.name), /version/);
});
