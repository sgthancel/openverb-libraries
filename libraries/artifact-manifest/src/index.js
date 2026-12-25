const namePattern = /^[a-z][a-z0-9-]{0,63}$/;
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const media = /^[a-z0-9!#$&^_.+-]+\/[a-z0-9!#$&^_.+-]+$/;
const matches = (value, pattern) => typeof value === "string" && pattern.test(value);
const label = value => typeof value === "string" && value.trim().length > 0 && value.length <= 256;

function artifact(reference) {
  if (!matches(reference?.id, uuid) || !matches(reference.mediaType, media) ||
      reference.mediaType.length > 127 || !Number.isSafeInteger(reference.byteLength) ||
      reference.byteLength < 0 || reference.byteLength > 64 * 1024 * 1024 ||
      !matches(reference.sha256, /^[0-9a-f]{64}$/)) {
    throw new TypeError("Invalid artifact reference.");
  }
  const { id, mediaType, byteLength, sha256, origin } = reference;
  const copy = { id, mediaType, byteLength, sha256 };
  if (origin !== undefined) {
    if (!label(origin?.receiptId) || !label(origin.verbId)) throw new TypeError("Invalid artifact origin.");
    copy.origin = { receiptId: origin.receiptId, verbId: origin.verbId };
  }
  return copy;
}

/** Build a portable JSON manifest from artifacts in one host-owned store. */
export function createArtifactManifest(entries) {
  if (!Array.isArray(entries) || entries.length < 1 || entries.length > 100) {
    throw new TypeError("Provide one to one hundred artifact entries.");
  }
  const names = new Set();
  return {
    version: 1,
    entries: Array.from(entries, entry => {
      if (!matches(entry?.name, namePattern) || names.has(entry.name)) {
        throw new TypeError("Expected unique lowercase artifact names.");
      }
      names.add(entry.name);
      return { name: entry.name, reference: artifact(entry.reference) };
    }),
  };
}

/** Resolve one named artifact using the host's authorized ArtifactStore. */
export async function readManifestArtifact(store, manifest, name, { mediaType } = {}) {
  if (manifest?.version !== 1) throw new TypeError("Unsupported artifact manifest version.");
  const entry = createArtifactManifest(manifest.entries).entries.find(item => item.name === name);
  if (!entry) throw new Error("Unknown artifact name.");
  if (mediaType !== undefined && entry.reference.mediaType !== mediaType) {
    throw new TypeError("Artifact media type does not match.");
  }
  return store.read(entry.reference);
}
