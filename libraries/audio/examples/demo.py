"""Verify installed audio editing and optionally a real local speech model."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from openverb_audio import load_manifest
from openverb_audio.audio import AudioSession, FasterWhisperTranscriber


def main():
    parser = ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument("--speech")
    args = parser.parse_args()
    if bool(args.model) != bool(args.speech):
        parser.error("Provide both a local model directory and a speech audio file.")

    with TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "source.flac"
        output = root / "edited.wav"
        rate = 16000
        samples = np.column_stack((np.full(rate, 0.25), np.full(rate, 0.5)))
        sf.write(source, samples, rate, subtype="PCM_24")
        original = source.read_bytes()
        transcriptions = []

        def fixture_transcriber(data, sample_rate, language):
            transcriptions.append((data.shape, sample_rate, language))
            return {"text": "Fixture text", "language": "en", "language_probability": 1.0,
                    "segments": [{"start": 0.0, "end": 0.1, "text": "Fixture text"}]}

        session = AudioSession(source, output, transcriber=fixture_transcriber)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            response = session.execute({"verb": verb, "params": params})
            assert response["status"] == "success" and response["verb"] == verb, response
            assert set(response["data"]) == contract[verb]
            return response["data"]

        before = execute("audio.inspect")
        assert (before["sample_rate"], before["channels"], before["frames"], before["duration"]) == (rate, 2, rate, 1.0)
        assert abs(before["peak"] - 0.5) < 1e-7
        assert execute("audio.trim", start=0.25, end=0.75)["frames"] == 8000
        assert execute("audio.gain", db=-6)["peak"] < 0.26
        previous = execute("audio.inspect")
        assert session.execute({"verb": "audio.gain", "params": {"db": 100}})["status"] == "error"
        assert execute("audio.inspect") == previous
        assert execute("audio.mixdown")["channels"] == 1
        assert abs(execute("audio.normalize", target_dbfs=-6)["peak"] - 10 ** (-6 / 20)) < 1e-12
        execute("audio.fade", direction="in", duration=0.1)
        execute("audio.fade", direction="out", duration=0.1)
        assert execute("audio.transcribe", language="en")["text"] == "Fixture text"
        assert transcriptions == [((8000, 1), rate, "en")]
        assert not output.exists()
        exported = execute("audio.export")
        assert exported["output"] == "edited.wav"
        edited, sample_rate = sf.read(output, always_2d=True)
        assert sample_rate == rate and edited.shape == (8000, 1)
        assert abs(edited[0, 0]) < 1e-7 and abs(edited[-1, 0]) < 1e-7
        assert abs(edited[4000, 0] - 10 ** (-6 / 20)) < 1e-6
        previous_output = output.read_bytes()
        assert session.execute({"verb": "audio.export", "params": {}})["status"] == "error"
        assert output.read_bytes() == previous_output and source.read_bytes() == original
        assert execute("audio.reset") == before
        second = AudioSession(source, root / "edited.flac")
        assert second.execute({"verb": "audio.transcribe", "params": {}})["status"] == "error"
        assert second.execute({"verb": "audio.export", "params": {}})["status"] == "success"
        assert sf.info(root / "edited.flac").format == "FLAC"

    if args.model:
        actual = AudioSession(args.speech, transcriber=FasterWhisperTranscriber(args.model))
        result = actual.execute({"verb": "audio.transcribe", "params": {"language": "en"}})
        assert result["status"] == "success", result
        assert result["data"]["segments"] and result["data"]["text"].strip()
        transcript = result["data"]["text"].lower()
        assert "quick" in transcript and "fox" in transcript, result["data"]["text"]
        print("Verified local Whisper speech recognition and timestamped segments.")
    print("Verified audio inspection, trim, gain, normalization, fades, mono mixdown, reset, protected WAV/FLAC exports, and transcription adapter contract.")


if __name__ == "__main__":
    main()
