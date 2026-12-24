import { createHash, randomUUID } from "node:crypto";
import { link, mkdir, open, unlink } from "node:fs/promises";
import { join, resolve } from "node:path";
import { isDeepStrictEqual } from "node:util";

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const media = /^[a-z0-9!#$&^_.+-]+\/[a-z0-9!#$&^_.+-]+$/i;
const headerLimit = 8192;
const digest = bytes => createHash("sha256").update(bytes).digest("hex");

function label(value, name, limit) {
  if (typeof value !== "string" || value.length > limit || !value.trim()) {
    throw new TypeError("Invalid " + name);
  }
  return value;
}

export class ArtifactStore {
  #directory;
  #maxBytes;

  constructor(directory, { maxBytes = 16 * 1024 * 1024 } = {}) {
    if (!Number.isSafeInteger(maxBytes) || maxBytes < 0 || maxBytes > 64 * 1024 * 1024) {
      throw new RangeError("maxBytes must be between 0 and 64 MiB.");
    }
    this.#directory = resolve(label(directory, "store directory", 32767));
    this.#maxBytes = maxBytes;
  }

  async put(data, { mediaType, receipt } = {}) {
    if (!(data instanceof Uint8Array)) throw new TypeError("Expected artifact bytes.");
    if (data.byteLength > this.#maxBytes) throw new RangeError("Artifact exceeds maxBytes.");
    if (!media.test(label(mediaType, "media type", 127))) throw new TypeError("Invalid media type.");
    const bytes = Buffer.from(data);
    const ref = {
      id: randomUUID(),
      mediaType: mediaType.toLowerCase(),
      byteLength: bytes.length,
      sha256: digest(bytes),
    };
    if (receipt !== undefined) {
      if (receipt?.status !== "ok") throw new TypeError("Expected a successful OpenVerb receipt.");
      ref.origin = {
        receiptId: label(receipt.id ?? receipt.executionId, "receipt ID", 256),
        verbId: label(receipt.verbId, "verb ID", 256),
      };
    }
    const header = Buffer.from(JSON.stringify(ref) + "\n");
    await mkdir(this.#directory, { recursive: true });
    const staged = join(this.#directory, "." + ref.id + ".tmp");
    const file = await open(staged, "wx");
    try {
      try {
        await file.writeFile(Buffer.concat([header, bytes]));
      } finally {
        await file.close();
      }
      // Publish the complete record without replacing an existing artifact.
      await link(staged, join(this.#directory, ref.id));
    } finally {
      await unlink(staged);
    }
    return ref;
  }

  async read(reference) {
    const ref = structuredClone(reference);
    if (typeof ref?.id !== "string" || !uuid.test(ref.id)) throw new TypeError("Invalid artifact ID.");
    if (!Number.isSafeInteger(ref.byteLength) || ref.byteLength < 0 || ref.byteLength > this.#maxBytes) {
      throw new RangeError("Invalid artifact length.");
    }
    const file = await open(join(this.#directory, ref.id), "r");
    try {
      const { size } = await file.stat();
      if (size <= ref.byteLength || size > ref.byteLength + headerLimit) {
        throw new Error("Artifact size mismatch.");
      }
      const record = Buffer.alloc(size);
      for (let offset = 0; offset < size;) {
        const { bytesRead } = await file.read(record, offset, size - offset, offset);
        if (!bytesRead) throw new Error("Incomplete artifact.");
        offset += bytesRead;
      }
      const separator = record.indexOf(10);
      if (separator < 0 || separator >= headerLimit) throw new Error("Invalid artifact metadata.");
      const stored = JSON.parse(record.subarray(0, separator).toString("utf8"));
      const bytes = record.subarray(separator + 1);
      if (!isDeepStrictEqual(stored, ref) || bytes.length !== ref.byteLength || digest(bytes) !== ref.sha256) {
        throw new Error("Artifact reference or content mismatch.");
      }
      return bytes;
    } finally {
      await file.close();
    }
  }
}
