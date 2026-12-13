import { execFile } from "node:child_process";
import { readFileSync } from "node:fs";
import { link, mkdtemp, rm, writeFile } from "node:fs/promises";
import { dirname, extname, join, resolve } from "node:path";
import { promisify } from "node:util";
import { createRuntime } from "@openverb/runtime";

const run = promisify(execFile);
const manifest = new URL("../verbs.json", import.meta.url);
const fps = 30;

export function loadVideoEditingVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

function frame(seconds) {
  const result = Math.round(seconds * fps);
  if (!Number.isSafeInteger(result) || seconds < 0) throw new RangeError("Invalid timeline time.");
  return result;
}

function seconds(frames) {
  return frames / fps;
}

function timestamp(frames) {
  return new Date(Math.round(seconds(frames) * 1000)).toISOString().slice(11, 23).replace(".", ",");
}

function describe({ id, start, end }) {
  return { id, start: seconds(start), end: seconds(end) };
}

export async function createVideoEditingRuntime({
  sources, destination, policy, onReceipt, onEvent, ffmpeg = "ffmpeg", ffprobe = "ffprobe",
}) {
  if (typeof policy !== "function") throw new TypeError("Expected a host OpenVerb policy.");
  if (!Array.isArray(sources) || !sources.length || sources.length > 16) {
    throw new RangeError("Expected between 1 and 16 host-selected clips.");
  }
  if (extname(destination).toLowerCase() !== ".mp4") throw new TypeError("Expected an MP4 destination.");
  const output = resolve(destination);
  const clips = [];
  const captions = [];
  for (const { id, path } of sources) {
    if (typeof id !== "string" || !id || clips.some((clip) => clip.id === id)) {
      throw new TypeError("Expected a unique nonempty clip ID.");
    }
    const input = resolve(path);
    if (![".mp4", ".mov"].includes(extname(input).toLowerCase())) {
      throw new TypeError("Expected a local MP4 or MOV source.");
    }
    const { stdout } = await run(ffprobe, [
      "-v", "error", "-protocol_whitelist", "file", "-f", "mov", "-select_streams", "V:0",
      "-show_entries", "stream=duration", "-of", "json", input,
    ], { timeout: 15000, windowsHide: true });
    const frames = Math.floor(Number(JSON.parse(stdout).streams[0]?.duration) * fps);
    if (!Number.isSafeInteger(frames) || frames < 1) throw new Error("Source has no usable video duration.");
    clips.push({ id, input, frames, start: 0, end: frames });
  }

  const duration = () => clips.reduce((sum, clip) => sum + clip.end - clip.start, 0);
  const publicClips = () => clips.map(describe);

  function getClip(id) {
    const clip = clips.find((item) => item.id === id);
    if (!clip) throw new Error("Unknown clip ID.");
    return clip;
  }

  async function exportSequence() {
    const sequence = clips.map((clip) => ({ ...clip }));
    const length = duration();
    const subtitles = captions.map((caption) => ({ ...caption }));
    if (length > 600 * fps) throw new RangeError("Export is limited to ten minutes.");
    const temp = await mkdtemp(join(dirname(output), ".openverb-video-"));
    try {
      const candidate = join(temp, "sequence.mp4");
      const args = ["-v", "error", "-nostdin", "-filter_complex_threads", "1"];
      const filters = sequence.map(({ input, start, end }, index) => {
        args.push("-protocol_whitelist", "file", "-f", "mov", "-i", input);
        return "[" + index + ":V:0]fps=30,trim=start_frame=" + start + ":end_frame=" + end +
          ",setpts=PTS-STARTPTS,scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2," +
          "pad=640:360:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v" + index + "]";
      });
      if (subtitles.length) {
        const srt = join(temp, "captions.srt");
        const blocks = subtitles.map(({ start, end, text }, index) =>
          (index + 1) + "\n" + timestamp(start) + " --> " + timestamp(end) + "\n" + text + "\n");
        await writeFile(srt, blocks.join("\n"), "utf8");
        args.push("-f", "srt", "-i", srt);
      }
      const labels = sequence.map((_, index) => "[v" + index + "]").join("");
      filters.push(labels + "concat=n=" + sequence.length + ":v=1:a=0[out]");
      args.push("-filter_complex", filters.join(";"), "-map", "[out]", "-c:v", "libx264",
        "-preset", "veryfast", "-movflags", "+faststart");
      if (subtitles.length) args.push("-map", sequence.length + ":s:0", "-c:s", "mov_text");
      await run(ffmpeg, [...args, candidate], { timeout: 180000, windowsHide: true });
      await link(candidate, output);
      return { format: "mp4", duration: seconds(length), captionCount: subtitles.length };
    } finally {
      await rm(temp, { recursive: true, force: true });
    }
  }

  const config = {
    verbs: loadVideoEditingVerbs(), policy, onReceipt, onEvent,
    handlers: {
      "video-editing/timeline.inspect": async () => ({
        clips: publicClips(),
        captions: captions.map(({ start, end, text }) => ({ start: seconds(start), end: seconds(end), text })),
      }),
      "video-editing/clip.trim": async (_, { id, start: from, end: to }) => {
        const clip = getClip(id);
        const start = frame(from);
        const end = frame(to);
        if (end <= start || end > clip.frames) throw new RangeError("Trim is outside the source interval.");
        const length = duration() - (clip.end - clip.start) + end - start;
        if (captions.some((caption) => caption.end > length)) {
          throw new RangeError("Trim would leave a caption outside the sequence.");
        }
        Object.assign(clip, { start, end });
        return { clip: describe(clip) };
      },
      "video-editing/clip.move": async (_, { id, index }) => {
        const clip = getClip(id);
        if (!Number.isInteger(index) || index < 0 || index >= clips.length) throw new RangeError("Invalid clip position.");
        clips.splice(clips.indexOf(clip), 1);
        clips.splice(index, 0, clip);
        return { clips: publicClips() };
      },
      "video-editing/caption.add": async (_, { start: from, end: to, text }) => {
        const start = frame(from);
        const end = frame(to);
        if (end <= start || end > duration() || end > 600 * fps ||
            captions.some((caption) => start < caption.end && end > caption.start)) {
          throw new RangeError("Caption must occupy an available sequence interval within ten minutes.");
        }
        if (!text.trim() || /[<>\p{Cc}\p{Cs}]/u.test(text)) throw new TypeError("Expected single-line plain text.");
        captions.push({ start, end, text });
        captions.sort((a, b) => a.start - b.start);
        return { caption: { start: seconds(start), end: seconds(end), text } };
      },
      "video-editing/sequence.export": exportSequence,
    },
  };
  return { introspect: loadVideoEditingVerbs, execute: (request) => createRuntime(config).execute(request) };
}
