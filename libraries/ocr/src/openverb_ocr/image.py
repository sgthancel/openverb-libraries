"""Local OCR for a host-selected image."""

from copy import deepcopy
from io import BytesIO
import math
from os import link, name
from pathlib import Path
from tempfile import NamedTemporaryFile

from openverb import create_executor, load_library
from PIL import Image, ImageOps
from rapidocr_onnxruntime import RapidOCR

from . import load_manifest


class OCRSession:
    """Recognize text in a single immutable image snapshot."""

    def __init__(self, source, destination=None, *, engine=None):
        self._destination = Path(destination).absolute() if destination is not None else None
        if self._destination is not None and self._destination.suffix.lower() != ".txt":
            raise ValueError("Choose a TXT output path.")
        with Image.open(source) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("Choose a single-frame image.")
            oriented = ImageOps.exif_transpose(image).convert("RGBA")
            background = Image.new("RGBA", oriented.size, "white")
            background.alpha_composite(oriented)
            rgb = background.convert("RGB")
            self._width, self._height = rgb.size
            stream = BytesIO()
            rgb.save(stream, format="PNG")
            self._image = stream.getvalue()
        self._engine = engine
        self._report = None
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "ocr.recognize": self._recognize,
            "ocr.export_text": self._export,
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

    def _recognize(self):
        if self._report is None:
            if self._engine is None:
                self._engine = RapidOCR()
            result, _elapsed = self._engine(self._image)
            lines = []
            if result is not None:
                for box, text, score in result:
                    points = [[float(x), float(y)] for x, y in box]
                    confidence = float(score)
                    if (len(points) != 4 or not all(math.isfinite(v) for point in points for v in point)
                            or not 0 <= confidence <= 1 or not isinstance(text, str)):
                        raise ValueError("Invalid OCR engine result.")
                    lines.append({"text": text, "confidence": confidence, "box": points})
            self._report = {"text": "\n".join(line["text"] for line in lines), "lines": lines,
                            "width": self._width, "height": self._height}
        return deepcopy(self._report)

    def _export(self):
        if self._destination is None:
            raise ValueError("The host must choose a TXT output path.")
        report = self._recognize()
        with NamedTemporaryFile(dir=self._destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            temporary.write_bytes(report["text"].encode("utf-8"))
            if name == "nt":
                temporary.rename(self._destination)
            else:
                link(temporary, self._destination)
        finally:
            temporary.unlink(missing_ok=True)
        return {"output": self._destination.name, "line_count": len(report["lines"])}
