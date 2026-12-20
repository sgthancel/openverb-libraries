# OpenVerb Audio

Inspect, edit and transcribe host-selected local audio files through the published Python OpenVerb executor.

```python
from openverb_audio.audio import AudioSession

session = AudioSession("recording.flac", "edited.wav")
session.execute({"verb": "audio.trim", "params": {"start": 0.5, "end": 5.0}})
session.execute({"verb": "audio.normalize", "params": {"target_dbfs": -3}})
session.execute({"verb": "audio.export", "params": {}})
```

| Verb | Behavior |
| --- | --- |
| audio.inspect | Return current sample rate, channel count, frames, duration, peak and RMS amplitude. |
| audio.trim | Retain a range of current audio in seconds, rounded to sample boundaries. |
| audio.gain | Apply gain in decibels, rejecting changes that would clip. |
| audio.normalize | Set peak level to a target at or below 0 dBFS. |
| audio.fade | Apply a linear fade in or out over a selected duration. |
| audio.mixdown | Average the current channels into mono. |
| audio.reset | Restore the original in-memory audio snapshot. |
| audio.export | Write edited samples to a new 24-bit PCM WAV or FLAC file. |
| audio.transcribe | Recognize speech using a host-configured transcription adapter. |

The adapter reads formats supported by the installed libsndfile backend, including WAV, FLAC and Ogg. Editing is local and in-memory. Export preserves source and existing destination files. The session requires nonempty finite samples. All time positions refer to the current edited audio. Normalizing silence leaves it unchanged; export rejects amplitudes above full scale.

## Speech recognition

Install the optional transcription extra and supply a complete local CTranslate2 Whisper model directory.

```sh
python -m pip install "openverb-audio[transcription]"
```

```python
from openverb_audio.audio import AudioSession, FasterWhisperTranscriber

session = AudioSession("speech.wav", transcriber=FasterWhisperTranscriber("/path/to/local/model"))
result = session.execute({"verb": "audio.transcribe", "params": {"language": "en"}})
```

The Faster Whisper adapter loads the host-selected model locally and returns text, language, language probability and timestamped segments measured against the current edited audio. It mixes channels to mono, resamples to 16 kHz using SoXR, and defaults to CPU inference with int8 computation. A host can instead supply a compatible callable accepting a samples array, sample rate and optional language, returning the same transcript fields. The base package does not download a speech model. Transcription requires a configured adapter.

The standard example verifies the installed editing implementation and transcription adapter contract. To verify real local recognition, provide a model and a test speech audio file containing "The quick brown fox jumps over the lazy dog" to `examples/demo.py --model PATH --speech FILE`.

Requires Python 3.11 or newer. Uses [SoundFile](https://python-soundfile.readthedocs.io/), NumPy, the published OpenVerb core, and optionally [Faster Whisper](https://github.com/SYSTRAN/faster-whisper).

```sh
python -m pip install openverb-audio
```
