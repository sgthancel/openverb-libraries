import { createHash } from "node:crypto";
import { createArtifactManifest } from "@openverb/artifact-manifest";
import { zipSync } from "fflate";

const extensions = new Map([
  ["application/json", ".json"],
  ["application/pdf", ".pdf"],
  ["text/csv", ".csv"],
  ["text/plain", ".txt"],
  ["image/png", ".png"],
]);
const maxSupportedBytes = 64 * 1024 * 1024;

/** Export files using only manifest names and the host-authorized store. */
export async function createArtifactBundle({ manifest, store, maxBytes = 16 * 1024 * 1024 }) {
  if (manifest?.version !== 1) throw new TypeError("Unsupported artifact manifest version.");
  if (!Number.isSafeInteger(maxBytes) || maxBytes < 0 || maxBytes > maxSupportedBytes) {
    throw new RangeError("maxBytes must be between 0 and 64 MiB.");
  }
  const { entries } = createArtifactManifest(manifest.entries);
  const total = entries.reduce((sum, { reference }) => sum + reference.byteLength, 0);
  if (total > maxBytes) throw new RangeError("Artifact payload exceeds maxBytes.");

  const index = { version: 1, entries: [] };
  // A flat file map avoids collisions with object properties and path namespaces.
  const files = Object.create(null);
  for (const { name, reference } of entries) {
    const stored = await store.read(reference);
    if (!(stored instanceof Uint8Array) || stored.byteLength !== reference.byteLength) {
      throw new Error("Artifact size mismatch: " + name);
    }
    const bytes = Buffer.from(stored);
    if (createHash("sha256").update(bytes).digest("hex") !== reference.sha256) {
      throw new Error("Artifact checksum mismatch: " + name);
    }
    const path = "files/artifact-" + name + (extensions.get(reference.mediaType) ?? ".bin");
    files[path] = bytes;
    const { mediaType, byteLength, sha256, origin } = reference;
    index.entries.push({ name, path, mediaType, byteLength, sha256, ...(origin && { origin }) });
  }
  files["manifest.json"] = new TextEncoder().encode(JSON.stringify(index, null, 2) + "\n");
  return zipSync(files);
}
