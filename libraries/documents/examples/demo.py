"""Execute and verify a project-report template workflow."""

from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document

from openverb_documents import load_manifest
from openverb_documents.docx import TemplateSession


def main():
    with TemporaryDirectory() as directory:
        source = Path(directory) / "template.docx"
        destination = Path(directory) / "report.docx"
        template = Document()
        title = template.add_heading("Report: ", level=1)
        title.add_run("{{pro").bold = True
        title.add_run("ject}} / {{status}}")
        cell = template.add_table(rows=1, cols=2).cell(0, 0).merge(
            template.tables[0].cell(0, 1)
        )
        cell.text = "{{project}} — reviewer: {{reviewer}}"
        template.save(source)
        before = source.read_bytes()
        session = TemplateSession(source, destination)

        assert {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]} == {
            "template.inspect": {"placeholders"},
            "template.fill": {"output", "replacements", "unresolved"},
        }
        assert session.execute({"verb": "template.inspect"}) == {
            "verb": "template.inspect", "status": "success",
            "data": {"placeholders": ["project", "status", "reviewer"]},
        }
        for action in (
            {"verb": "template.fill", "params": {"values": {"project": 12}}},
            {"verb": "template.export_pdf"},
        ):
            assert session.execute(action)["status"] == "error"
        assert not destination.exists()

        action = {"verb": "template.fill", "params": {"values": {
            "project": "Bridge & Rail", "status": "Ready",
        }}}
        assert session.execute(action) == {
            "verb": "template.fill", "status": "success", "data": {
                "output": destination.name,
                "replacements": {"project": 2, "status": 1},
                "unresolved": ["reviewer"],
            },
        }
        report = Document(destination)
        assert report.paragraphs[0].text == "Report: Bridge & Rail / Ready"
        assert report.paragraphs[0].runs[1].bold is True
        assert report.tables[0].cell(0, 0).text == "Bridge & Rail — reviewer: {{reviewer}}"
        assert source.read_bytes() == before
        output_bytes = destination.read_bytes()
        assert session.execute(action)["status"] == "error"
        assert destination.read_bytes() == output_bytes
        print("Verified replacements, formatting, unresolved keys, and no-overwrite export.")


if __name__ == "__main__":
    main()
