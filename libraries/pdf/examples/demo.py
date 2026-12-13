"""Verify a complete PDF form and packet workflow through OpenVerb."""

from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfReader
from reportlab.pdfgen import canvas

from openverb_pdf import load_manifest
from openverb_pdf.packet import PdfSession


def build_packet(directory):
    source = directory / "review-form.pdf"
    attachment = directory / "supporting-notes.pdf"
    filled = directory / "filled-form.pdf"
    packet = directory / "review-packet.pdf"

    form = canvas.Canvas(str(source), pagesize=(420, 280))
    form.setFont("Helvetica-Bold", 20)
    form.drawString(36, 229, "Project review")
    form.setFont("Helvetica", 11)
    form.drawString(36, 183, "Project name")
    form.acroForm.textfield(name="project", x=36, y=150, width=300, height=24, maxlen=50)
    form.drawString(36, 114, "Reviewer")
    form.acroForm.textfield(name="reviewer", x=36, y=81, width=300, height=24, maxlen=50)
    form.showPage()
    form.save()

    notes = canvas.Canvas(str(attachment), pagesize=(420, 280))
    notes.setFont("Helvetica-Bold", 20)
    notes.drawString(36, 229, "Supporting notes")
    notes.setFont("Helvetica", 11)
    notes.drawString(36, 190, "Review the drawing and confirm the project status.")
    notes.showPage()
    notes.save()

    before_form, before_notes = source.read_bytes(), attachment.read_bytes()
    session = PdfSession(source, filled)
    values = {"project": "Bridge & Rail", "reviewer": "Review team"}
    action = {"verb": "pdf.fill_form", "params": {"values": values}}
    assert {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]} == {
        "pdf.inspect_form": {"fields"}, "pdf.fill_form": {"output", "fields"},
        "pdf.merge": {"output", "page_count"},
    }
    assert session.execute({"verb": "pdf.inspect_form"}) == {
        "verb": "pdf.inspect_form", "status": "success", "data": {
            "fields": [{"name": "project", "value": ""}, {"name": "reviewer", "value": ""}],
        },
    }
    unknown = session.execute({"verb": "pdf.fill_form", "params": {"values": {"missing": "x"}}})
    assert unknown["status"] == "error" and "unsupported text fields" in unknown["error_message"]
    assert session.execute({"verb": "pdf.flatten"})["status"] == "error"
    assert not filled.exists()
    assert session.execute(action) == {
        "verb": "pdf.fill_form", "status": "success",
        "data": {"output": filled.name, "fields": ["project", "reviewer"]},
    }
    filled_bytes = filled.read_bytes()
    assert session.execute(action)["status"] == "error"
    assert filled.read_bytes() == filled_bytes

    result = PdfSession(filled, packet, attachments=[attachment]).execute({"verb": "pdf.merge"})
    assert result == {"verb": "pdf.merge", "status": "success", "data": {
        "output": packet.name, "page_count": 2,
    }}
    for path in (filled, packet):
        reader = PdfReader(path)
        assert {name: field["/V"] for name, field in reader.get_fields().items()} == values
        widgets = [ref.get_object() for ref in reader.pages[0]["/Annots"]]
        assert {widget["/T"]: widget["/V"] for widget in widgets} == values
        assert all(widget["/AP"]["/N"].get_data() for widget in widgets)
        assert "Project review" in reader.pages[0].extract_text()
    assert "Supporting notes" in PdfReader(packet).pages[1].extract_text()
    assert source.read_bytes() == before_form and attachment.read_bytes() == before_notes
    return packet


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        build_packet(Path(directory))
        print("Verified interactive fields, appearances, page order, and no-overwrite output.")
