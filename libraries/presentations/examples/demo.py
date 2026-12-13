"""Verify the PowerPoint template actions against a reopened deck."""

from pathlib import Path
from tempfile import TemporaryDirectory

from pptx import Presentation
from pptx.util import Inches

from openverb_presentations import load_manifest
from openverb_presentations.pptx import PresentationSession


def main():
    with TemporaryDirectory() as directory:
        source = Path(directory) / "review-template.pptx"
        destination = Path(directory) / "monthly-review.pptx"
        template = Presentation()
        slide = template.slides.add_slide(template.slide_layouts[5])
        title = slide.shapes.title.text_frame.paragraphs[0]
        title.add_run().text = "Monthly review | "
        first = title.add_run()
        first.text = "{{per"
        first.font.bold = True
        title.add_run().text = "iod}}"
        table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(8), Inches(1.5)).table
        table.cell(0, 0).text = "Revenue"
        table.cell(0, 1).text = "{{revenue}}"
        table.cell(1, 0).text = "Owner"
        table.cell(1, 1).text = "{{owner}}"
        second = template.slides.add_slide(template.slide_layouts[6])
        textbox = second.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1))
        textbox.text = "Review notes for {{period}}"
        paragraph = textbox.text_frame.add_paragraph()
        link = paragraph.add_run()
        link.text = "{{link}}"
        link.hyperlink.address = "https://example.com/"
        paragraph.add_run().text = "{{bro"
        paragraph.add_line_break()
        paragraph.add_run().text = "ken}}"
        template.save(source)
        before = source.read_bytes()

        session = PresentationSession(source, destination)
        manifest = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
        covered = set()

        def run(verb, params=None):
            return session.execute({"verb": verb, "params": {} if params is None else params})

        def check(verb, expected, params=None):
            response = run(verb, params)
            assert response == {"verb": verb, "status": "success", "data": expected}, response
            assert set(expected) == manifest[verb]
            covered.add(verb)

        check("slide.list", {"slides": [
            {"slide_id": slide.slide_id, "position": 1, "title": "Monthly review | {{period}}"},
            {"slide_id": second.slide_id, "position": 2, "title": ""},
        ]})
        check("deck.inspect_template", {"placeholders": ["period", "revenue", "owner"]})
        for verb, params in [
            ("deck.fill_template", {"values": {"revenue": float("inf")}}),
            ("deck.fill_template", {"values": {"owner": "First\nSecond"}}),
            ("slide.delete", {}),
        ]:
            assert run(verb, params)["status"] == "error"
        assert not destination.exists()
        params = {"values": {"period": "November", "revenue": 125000, "link": "ignored", "broken": "ignored"}}
        check("deck.fill_template", {
            "output": destination.name, "replacements": {"period": 2, "revenue": 1}, "unresolved": ["owner"],
        }, params)
        assert covered == set(manifest)

        reopened = Presentation(destination)
        assert len(reopened.slides) == 2
        updated_title = reopened.slides[0].shapes.title.text_frame.paragraphs[0]
        assert updated_title.text == "Monthly review | November"
        assert updated_title.runs[1].text == "November" and updated_title.runs[1].font.bold is True
        updated_table = next(shape.table for shape in reopened.slides[0].shapes if shape.has_table)
        assert updated_table.cell(0, 1).text == "125000"
        assert updated_table.cell(1, 1).text == "{{owner}}"
        notes = reopened.slides[1].shapes[0].text_frame.paragraphs
        assert notes[0].text == "Review notes for November"
        assert notes[1].text == "{{link}}{{bro\vken}}"
        assert notes[1].runs[0].hyperlink.address == "https://example.com/"
        assert source.read_bytes() == before
        saved = destination.read_bytes()
        assert run("deck.fill_template", params)["status"] == "error"
        assert destination.read_bytes() == saved
        print("Verified slide order, text and table replacements, formatting, and no-overwrite export.")


if __name__ == "__main__":
    main()
