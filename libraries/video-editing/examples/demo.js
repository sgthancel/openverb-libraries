import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createVideoEditingRuntime } from "@openverb/video-editing";

const temp = mkdtempSync(join(tmpdir(), "openverb-video-demo-"));
const ffmpeg = (...args) => execFileSync("ffmpeg", ["-v", "error", "-nostdin", ...args]);
try {
  const sources = ["red", "blue"].map((id) => {
    const path = join(temp, id + " source.mp4");
    ffmpeg("-f", "lavfi", "-i", "color=" + id + ":s=160x90:r=30:d=2", "-c:v", "libx264", path);
    return { id, path };
  });
  const originals = sources.map(({ path }) => readFileSync(path));
  const destination = join(temp, "edited sequence.mp4");
  const runtime = await createVideoEditingRuntime({
    sources, destination,
    policy: async (verb, actor) => !verb.effects.length || actor.id === "editor"
      ? { decision: "allow", reasons: [] }
      : { decision: "deny", code: "EDITOR_REQUIRED", message: "Editor required.", reasons: [] },
  });
  const execute = (verbId, args = {}, id = "editor") => runtime.execute({
    verbId, args, actor: { type: "user", id }, context: { tenantId: "fixture" },
  });
  const covered = new Set();
  async function ok(verb, args) {
    const response = await execute(verb, args);
    assert.equal(response.ok, true, JSON.stringify(response));
    assert.equal(response.receipt.status, "ok");
    assert.equal(response.receipt.verbId, verb);
    covered.add(verb);
    return response.result;
  }

  assert.deepEqual((await ok("timeline.inspect")).clips.map(({ id }) => id), ["red", "blue"]);
  assert.equal((await execute("clip.trim", { id: "blue", start: 0, end: 1 }, "viewer")).denied, true);
  assert.equal((await execute("clip.trim", { id: "blue", start: 0, end: 10 })).ok, false);
  assert.deepEqual(await ok("clip.trim", { id: "blue", start: 0.5, end: 1.5 }),
    { clip: { id: "blue", start: 0.5, end: 1.5 } });
  assert.deepEqual((await ok("clip.move", { id: "blue", index: 0 })).clips.map(({ id }) => id), ["blue", "red"]);
  await ok("caption.add", { start: 0.2, end: 0.8, text: "Blue comes first" });
  assert.equal((await execute("caption.add", { start: 0, end: 1, text: "Overlap" })).ok, false);
  assert.equal((await execute("sequence.export", {}, "viewer")).denied, true);
  assert.deepEqual(await ok("sequence.export"), { format: "mp4", duration: 3, captionCount: 1 });
  const encoded = readFileSync(destination);
  assert.equal((await execute("sequence.export")).ok, false);
  assert.deepEqual(readFileSync(destination), encoded);

  const media = JSON.parse(execFileSync("ffprobe", [
    "-v", "error", "-show_entries", "format=duration:stream=codec_name", "-of", "json", destination,
  ], { encoding: "utf8" }));
  assert.equal(Number(media.format.duration), 3);
  assert.deepEqual(media.streams.map(({ codec_name }) => codec_name), ["h264", "mov_text"]);
  const subtitle = ffmpeg("-i", destination, "-map", "0:s:0", "-f", "srt", "-").toString();
  assert.match(subtitle, /00:00:00,200 --> 00:00:00,800[\s\S]*Blue comes first/);
  for (const [time, expected] of [["0.5", 2], ["1.5", 0]]) {
    const pixel = ffmpeg("-ss", time, "-i", destination, "-frames:v", "1", "-vf", "scale=1:1",
      "-pix_fmt", "rgb24", "-f", "rawvideo", "-");
    assert.equal(pixel.length, 3);
    assert.ok(pixel[expected] > 200);
    assert.ok(pixel[2 - expected] < 25);
  }
  assert.deepEqual(sources.map(({ path }) => readFileSync(path)), originals);
  assert.deepEqual(covered, new Set(runtime.introspect().map(({ id }) => id)));
  console.log("Verified clip order, trim duration, actual encoded frames, captions, and policy receipts.");
} finally {
  rmSync(temp, { recursive: true, force: true });
}
