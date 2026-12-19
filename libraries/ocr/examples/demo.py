"""Verify the installed OCR package using real inference on generated images."""

from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from openverb_ocr import load_manifest
from openverb_ocr.image import OCRSession


def main():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "document.png"
        output = root / "recognized.txt"
        image = Image.new("RGB", (800, 240), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=64)
        draw.text((40, 40), "HELLO WORLD", font=font, fill="black")
        draw.text((40, 125), "12345", font=font, fill="black")
        image.save(source)
        original = source.read_bytes()
        session = OCRSession(source, output)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, active=session):
            response = active.execute({"verb": verb, "params": {}})
            assert response["status"] == "success" and response["verb"] == verb, response
            assert set(response["data"]) == contract[verb]
            return response["data"]

        report = execute("ocr.recognize")
        assert (report["width"], report["height"]) == (800, 240)
        assert "HELLO WORLD" in report["text"].upper(), report
        assert "12345" in report["text"], report
        assert len(report["lines"]) >= 2
        for line in report["lines"]:
            assert 0 <= line["confidence"] <= 1
            assert len(line["box"]) == 4 and all(len(point) == 2 for point in line["box"])
        assert not output.exists()
        report["lines"].clear()
        report = execute("ocr.recognize")
        assert execute("ocr.export_text") == {"output": "recognized.txt", "line_count": len(report["lines"])}
        assert output.read_bytes() == report["text"].encode("utf-8")
        previous = output.read_bytes()
        assert session.execute({"verb": "ocr.export_text", "params": {}})["status"] == "error"
        assert output.read_bytes() == previous and source.read_bytes() == original
        blank = root / "blank.png"
        Image.new("RGB", (300, 150), "white").save(blank)
        assert execute("ocr.recognize", OCRSession(blank))["lines"] == []
        assert OCRSession(blank).execute({"verb": "ocr.export_text", "params": {}})["status"] == "error"
    print("Verified real OCR inference, text lines, coordinates, confidence, blank images, and protected UTF-8 export.")


if __name__ == "__main__":
    main()
