"""Local sampled audio editing and optional offline speech recognition."""

import math
from os import link, name
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import soundfile as sf
from openverb import create_executor, load_library

from . import load_manifest


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite number.")
    return float(value)


class FasterWhisperTranscriber:
    """Recognize speech with a host-selected, complete local CTranslate2 Whisper model."""

    def __init__(self, model_path, *, device="cpu", compute_type="int8"):
        path = Path(model_path).resolve(strict=True)
        if not path.is_dir() or not all((path / file).is_file() for file in ("model.bin", "config.json", "tokenizer.json")):
            raise ValueError("Choose a complete local faster-whisper model directory.")
        from faster_whisper import WhisperModel

        self._model = WhisperModel(str(path), device=device, compute_type=compute_type, local_files_only=True)

    def __call__(self, samples, sample_rate, language=None):
        import soxr

        mono = np.sum(samples / samples.shape[1], axis=1)
        if not np.isfinite(mono).all() or np.max(np.abs(mono)) > 1.0:
            raise ValueError("Normalize audio before speech recognition.")
        audio = mono.astype(np.float32)
        if sample_rate != 16000:
            audio = soxr.resample(audio, sample_rate, 16000)
        if not len(audio) or not np.isfinite(audio).all():
            raise ValueError("Audio is too short or invalid for transcription.")
        segments, info = self._model.transcribe(audio, language=language, beam_size=5)
        duration = len(samples) / sample_rate
        result = []
        for segment in segments:
            start = min(max(float(segment.start), 0.0), duration)
            end = min(max(float(segment.end), start), duration)
            if segment.text.strip():
                result.append({"start": start, "end": end, "text": segment.text.strip()})
        return {"text": " ".join(segment["text"] for segment in result),
                "language": info.language, "language_probability": float(info.language_probability),
                "segments": result}


class AudioSession:
    """Edit a host-selected audio snapshot in memory and export explicitly."""

    def __init__(self, source, destination=None, *, transcriber=None):
        self._destination = Path(destination).absolute() if destination is not None else None
        if self._destination is not None and self._destination.suffix.lower() not in (".wav", ".flac"):
            raise ValueError("Choose a WAV or FLAC output path.")
        if transcriber is not None and not callable(transcriber):
            raise TypeError("Expected a transcription adapter.")
        samples, sample_rate = sf.read(source, dtype="float64", always_2d=True)
        if not len(samples) or sample_rate <= 0 or not np.isfinite(samples).all():
            raise ValueError("Expected nonempty, finite audio samples.")
        self._original = samples.copy()
        self._samples = samples
        self._sample_rate = sample_rate
        self._transcriber = transcriber
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "audio.inspect": self._inspect, "audio.trim": self._trim, "audio.gain": self._gain,
            "audio.normalize": self._normalize, "audio.fade": self._fade, "audio.mixdown": self._mixdown,
            "audio.reset": self._reset, "audio.export": self._export, "audio.transcribe": self._transcribe,
        }.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @staticmethod
    def _wrap(verb, handler):
        def run(params):
            return {"verb": verb, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _inspect(self):
        peak = float(np.max(np.abs(self._samples)))
        rms = float(peak * np.sqrt(np.mean((self._samples / peak) ** 2))) if peak else 0.0
        return {"sample_rate": self._sample_rate, "channels": self._samples.shape[1],
                "frames": len(self._samples), "duration": len(self._samples) / self._sample_rate,
                "peak": peak, "rms": rms}

    def _trim(self, start, end):
        start, end = number(start), number(end)
        if not 0 <= start < end <= len(self._samples) / self._sample_rate:
            raise ValueError("Choose a valid time range.")
        first, last = round(start * self._sample_rate), round(end * self._sample_rate)
        if first >= last:
            raise ValueError("Trim range must contain at least one frame.")
        self._samples = self._samples[first:last].copy()
        return self._inspect()

    def _gain(self, db):
        multiplier = 10.0 ** (number(db) / 20.0)
        with np.errstate(over="ignore", invalid="ignore"):
            adjusted = self._samples * multiplier
        if not np.isfinite(adjusted).all() or np.max(np.abs(adjusted)) > 1.0:
            raise ValueError("Gain would clip audio.")
        self._samples = adjusted
        return self._inspect()

    def _normalize(self, target_dbfs):
        target = number(target_dbfs)
        if target > 0:
            raise ValueError("Peak target must be at or below 0 dBFS.")
        peak = float(np.max(np.abs(self._samples)))
        if peak:
            self._samples = (self._samples / peak) * (10.0 ** (target / 20.0))
        return self._inspect()

    def _fade(self, direction, duration):
        duration = number(duration)
        if direction not in ("in", "out") or not 0 < duration <= len(self._samples) / self._sample_rate:
            raise ValueError("Choose a fade direction and duration within the audio.")
        frames = round(duration * self._sample_rate)
        if frames < 1:
            raise ValueError("Fade must contain at least one frame.")
        ramp = np.linspace(0.0, 1.0, frames)
        if direction == "in":
            self._samples[:frames] *= ramp[:, None]
        else:
            self._samples[-frames:] *= ramp[::-1, None]
        return self._inspect()

    def _mixdown(self):
        with np.errstate(over="ignore", invalid="ignore"):
            mixed = np.sum(self._samples / self._samples.shape[1], axis=1, keepdims=True)
        if not np.isfinite(mixed).all():
            raise ValueError("Mixdown produced nonfinite samples.")
        self._samples = mixed
        return self._inspect()

    def _reset(self):
        self._samples = self._original.copy()
        return self._inspect()

    def _export(self):
        if self._destination is None:
            raise ValueError("The host must select an audio output path.")
        if np.max(np.abs(self._samples)) > 1.0:
            raise ValueError("Normalize or reduce gain before exporting audio that would clip.")
        file_format = "FLAC" if self._destination.suffix.lower() == ".flac" else "WAV"
        with NamedTemporaryFile(dir=self._destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            sf.write(temporary, self._samples, self._sample_rate, format=file_format, subtype="PCM_24")
            if name == "nt":
                temporary.rename(self._destination)
            else:
                link(temporary, self._destination)
        finally:
            temporary.unlink(missing_ok=True)
        return {"output": self._destination.name, **self._inspect()}

    def _transcribe(self, language=None):
        if self._transcriber is None:
            raise ValueError("The host must configure a transcription adapter.")
        if language is not None and (not isinstance(language, str) or not language.strip()):
            raise ValueError("Choose a valid language code.")
        result = self._transcriber(self._samples.copy(), self._sample_rate, language)
        if not isinstance(result, dict) or set(result) != {"text", "language", "language_probability", "segments"}:
            raise ValueError("Invalid transcription result.")
        if not isinstance(result["text"], str) or not isinstance(result["language"], str) or not result["language"]:
            raise ValueError("Invalid transcription text or language.")
        confidence = number(result["language_probability"])
        if not 0 <= confidence <= 1 or not isinstance(result["segments"], list):
            raise ValueError("Invalid transcription probability or segments.")
        duration = len(self._samples) / self._sample_rate
        for item in result["segments"]:
            if (not isinstance(item, dict) or set(item) != {"start", "end", "text"}
                    or not isinstance(item["text"], str) or not 0 <= number(item["start"]) <= number(item["end"]) <= duration):
                raise ValueError("Invalid transcription segment.")
        return result
