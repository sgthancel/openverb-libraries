import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { ArtifactStore } from "@openverb/artifacts";

async function fixture(run) {
  const root = await mkdtemp(join(tmpdir(), "artifact-test-"));
  try {
    await run(new ArtifactStore(root, { maxBytes: 8 }), root);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
}

test("serializable references preserve bytes and optional provenance across store instances", () =>
  fixture(async (store, root) => {
    const bytes = Buffer.from([0, 10, 255]);
    const ref = await store.put(bytes, { mediaType: "Application/Octet-Stream",
      receipt: { status: "ok", executionId: "execution-1", verbId: "file.export" } });
    assert.equal(ref.mediaType, "application/octet-stream");
    assert.deepEqual(ref.origin, { receiptId: "execution-1", verbId: "file.export" });
    assert.deepEqual(await new ArtifactStore(root).read(JSON.parse(JSON.stringify(ref))), bytes);
    const empty = await store.put(new Uint8Array(), { mediaType: "text/plain" });
    assert.equal((await store.read(empty)).length, 0);
  }));

test("rejects forged references, traversal, oversized data, and corrupted records", () =>
  fixture(async (store, root) => {
    await assert.rejects(store.put(Buffer.alloc(9), { mediaType: "text/plain" }), /maxBytes/);
    await assert.rejects(store.put(Buffer.alloc(0), { mediaType: "text/plain", receipt: { status: "denied" } }), /successful/);
    await assert.rejects(store.read({ id: "../outside", byteLength: 0 }), /Invalid artifact ID/);
    const ref = await store.put(Buffer.from("yes"), { mediaType: "text/plain" });
    await assert.rejects(store.read({ ...ref, mediaType: "text/html" }), /mismatch/);
    await writeFile(join(root, ref.id), JSON.stringify(ref) + "\nno!");
    await assert.rejects(store.read(ref), /mismatch/);
  }));
