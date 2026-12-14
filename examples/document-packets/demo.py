"""Verify the packet contents and page order using published adapters."""

from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

from build_packet import build_packet, describe


def main():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        template = root / "template.docx"
        document = Document()
        document.add_heading("Project {{project}}", level=1)
        document.save(template)
        attachments = [root / "notes.pdf", root / "summary.pdf"]
        for path in attachments:
            canvas = Canvas(str(path))
            canvas.drawString(50, 730, path.stem.upper())
            canvas.save()
        originals = [describe(path) for path in [template, *attachments]]
        output = root / "packet.pdf"
        try:
            build_packet(template, {}, attachments, output)
        except ValueError as error:
            assert "project" in str(error)
        else:
            raise AssertionError("Missing template values were accepted.")
        assert not output.exists()

        result = build_packet(template, {"project": "Bridge Review"}, attachments, output)
        assert result == {
            "inputs": {"template": originals[0], "attachments": originals[1:]},
            "packet": {**describe(output), "page_count": 3},
        }
        pages = [page.extract_text() for page in PdfReader(output).pages]
        assert len(pages) == 3
        assert "Project Bridge Review" in pages[0]
        assert "NOTES" in pages[1] and "SUMMARY" in pages[2]
        assert originals == [describe(path) for path in [template, *attachments]]

        try:
            build_packet(template, {"project": "New Project"}, attachments, output)
        except ValueError:
            pass
        else:
            raise AssertionError("Existing packet was overwritten.")
        assert result["packet"]["sha256"] == describe(output)["sha256"]
    print("Verified DOCX fill, LibreOffice conversion, PDF page order, input checksums, and no-overwrite output.")


if __name__ == "__main__":
    main()
