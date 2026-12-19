# OpenVerb OCR

Recognize text in host-selected still images with the published Python OpenVerb executor and a local RapidOCR ONNX Runtime adapter. The bundled recognition models support Chinese and English text, including Latin letters and digits. The engine runs on the CPU and does not need a separate OCR executable or a cloud service.

```python
from openverb_ocr.image import OCRSession

session = OCRSession("scan.png", "recognized.txt")
result = session.execute({"verb": "ocr.recognize", "params": {}})
print(result["data"]["text"])
```

| Verb | Behavior |
| --- | --- |
| `ocr.recognize` | Return recognized text, text lines, confidence scores, and four-point pixel coordinates. |
| `ocr.export_text` | Save the recognized text as UTF-8 in a new host-selected TXT file. |

The session snapshots a single still image (for example PNG, JPEG, or single-page TIFF). EXIF orientation is applied before recognition, and transparent pixels are composited onto white. Coordinates reference that oriented image. The result preserves the engine's line order and uses newlines between recognized lines. Confidence scores are between zero and one; a blank image returns an empty text and line list. Recognition can miss or misread text. The current adapter uses the engine's default detection and recognition thresholds.

The host can provide a compatible engine through the constructor's `engine` argument. It receives PNG bytes and returns the same pair as RapidOCR 1.4.4: a list of `[box, text, confidence]` entries (or None for no results), and timing information. Existing output files are preserved. PDF documents and multipage images require separate page rendering before recognition.

Requires Python 3.11 or 3.12 because the bundled-model adapter uses RapidOCR ONNX Runtime 1.4.4. Install with:

```sh
python -m pip install openverb-ocr
```

The package depends on [OpenVerb](https://pypi.org/project/openverb/), [RapidOCR ONNX Runtime](https://pypi.org/project/rapidocr-onnxruntime/1.4.4/), and [Pillow](https://pypi.org/project/Pillow/).
