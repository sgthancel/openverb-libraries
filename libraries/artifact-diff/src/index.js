import { createArtifactManifest } from "@openverb/artifact-manifest";

function byName(manifest) {
  if (manifest?.version !== 1) throw new TypeError("Unsupported artifact manifest version.");
  const { entries } = createArtifactManifest(manifest.entries);
  return new Map(entries.map(({ name, reference }) => [name, reference]));
}

/** Compare reference metadata without opening artifacts. */
export function compareArtifactManifests(baseline, candidate) {
  const left = byName(baseline);
  const right = byName(candidate);
  const names = [...new Set([...left.keys(), ...right.keys()])].sort();
  const changes = [];
  for (const name of names) {
    const before = left.get(name);
    const after = right.get(name);
    if (!before) changes.push({ name, status: "added", after });
    else if (!after) changes.push({ name, status: "removed", before });
    else {
      const contentChanged = before.sha256 !== after.sha256 || before.byteLength !== after.byteLength;
      const mediaTypeChanged = before.mediaType !== after.mediaType;
      if (contentChanged || mediaTypeChanged) {
        changes.push({ name, status: "changed", contentChanged, mediaTypeChanged, before, after });
      }
    }
  }
  return { comparison: changes.length ? "changed" : "unchanged", changes };
}
