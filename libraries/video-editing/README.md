# OpenVerb Video Editing

`@openverb/video-editing` edits a single sequence of host-selected local MP4 or MOV clips. The Node.js adapter uses the OpenVerb runtime and requires FFmpeg and FFprobe with H.264 encoding support (`libx264`).

| Verb | Behavior |
| --- | --- |
| `timeline.inspect` | List the ordered clips, source ranges, and sequence captions. |
| `clip.trim` | Set a clip's start and end in source seconds, snapped to 30 fps. |
| `clip.move` | Move a clip to a zero-based position. |
| `caption.add` | Add a non-overlapping, single-line caption in sequence seconds. Captions stay at their sequence time when clips move. |
| `sequence.export` | Encode an H.264 MP4 with a selectable caption track at the host-selected destination. |

The pilot exports the video track at 640 × 360 and 30 fps with letterboxing. Audio editing and export are outside this release. Supply up to 16 clips and trim the sequence to at most 10 minutes before exporting. The destination directory must exist and support hard links. Export preserves source media and any existing destination.

Create the runtime with `await createVideoEditingRuntime({ sources: [{ id: "take", path: "take.mp4" }], destination: "edited.mp4", policy })` and call `execute` with a standard OpenVerb request. The host controls the input paths, destination, and authorization policy. The installed demo builds and verifies a sample export.
