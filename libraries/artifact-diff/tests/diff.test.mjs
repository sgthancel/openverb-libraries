import assert from "node:assert/strict";
import test from "node:test";
import { createArtifactManifest } from "@openverb/artifact-manifest";
import { compareArtifactManifests as compare } from "@openverb/artifact-diff";

const reference = {
  id: "69e10914-002d-4eb2-960f-662aef6cfa7a", mediaType: "text/csv",
  byteLength: 20, sha256: "0".repeat(64),
};
const entry = (name, fields = {}) => ({ name, reference: { ...reference, ...fields } });

test("reports additions, removals, content changes and media type changes by name", () => {
  const left = createArtifactManifest([entry("sales"), entry("notes"), entry("chart")]);
  const right = createArtifactManifest([
    entry("summary"), entry("sales", { sha256: "1".repeat(64) }), entry("chart", { mediaType: "text/plain" }),
  ]);
  const diff = compare(left, right);
  assert.equal(diff.comparison, "changed");
  assert.deepEqual(diff.changes.map(({ name, status, contentChanged, mediaTypeChanged }) =>
    [name, status, contentChanged, mediaTypeChanged]), [
    ["chart", "changed", false, true], ["notes", "removed", undefined, undefined],
    ["sales", "changed", true, false], ["summary", "added", undefined, undefined],
  ]);
});

test("ignores reordered entries and new storage or receipt IDs and rejects unsupported manifests", () => {
  const left = createArtifactManifest([entry("sales"), entry("chart")]);
  const right = createArtifactManifest([entry("chart"), entry("sales", {
    id: "79e10914-002d-4eb2-960f-662aef6cfa7a",
    origin: { receiptId: "new", verbId: "view.export" },
  })]);
  assert.deepEqual(compare(left, right), { comparison: "unchanged", changes: [] });
  assert.throws(() => compare(left, { ...right, version: 2 }), /version/);
  assert.throws(() => compare(left, { ...right, entries: [entry("sales"), entry("sales")] }), /unique/);
});
