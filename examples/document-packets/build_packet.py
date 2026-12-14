"""Compose the published OpenVerb Documents and PDF adapters with LibreOffice."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from openverb_documents.docx import TemplateSession
from openverb_pdf.packet import PdfSession


def execute(session, verb, **params):
    result = session.execute({"verb": verb, "params": params})
    if result["status"] != "success":
        raise RuntimeError(result["error_message"])
    return result["data"]


def describe(path):
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"name": path.name, "sha256": checksum}


def build_packet(template, values, attachments, output, *, soffice="soffice"):
    template = Path(template).resolve()
    attachments = [Path(path).resolve() for path in attachments]
    output = Path(output)
    if not attachments:
        raise ValueError("Select at least one PDF attachment.")
    inputs = {"template": describe(template), "attachments": [describe(path) for path in attachments]}
    if output.suffix.lower() != ".pdf" or output.exists():
        raise ValueError("Select a new PDF output path.")

    with TemporaryDirectory() as folder:
        scratch = Path(folder)
        filled = scratch / "cover.docx"
        cover = scratch / "cover.pdf"
        session = TemplateSession(template, filled)
        required = set(execute(session, "template.inspect")["placeholders"])
        if not isinstance(values, dict) or set(values) != required:
            raise ValueError("Supply exactly these template keys: " + ", ".join(sorted(required)))
        fill = execute(session, "template.fill", values=values)
        if fill["unresolved"]:
            raise RuntimeError("Unresolved placeholders: " + ", ".join(fill["unresolved"]))

        command = [soffice, f"-env:UserInstallation={(scratch / 'profile').as_uri()}",
                   "--headless", "--convert-to", "pdf:writer_pdf_Export", "--outdir",
                   str(scratch), str(filled)]
        process = subprocess.run(command, capture_output=True, text=True, timeout=90, check=False)
        if process.returncode or not cover.is_file():
            raise RuntimeError("LibreOffice did not produce a PDF: " + process.stderr.strip())

        if inputs != {"template": describe(template), "attachments": [describe(path) for path in attachments]}:
            raise RuntimeError("An input changed while preparing the packet.")
        packet = execute(PdfSession(cover, output, attachments=attachments), "pdf.merge")
    return {"inputs": inputs, "packet": {**describe(output), "page_count": packet["page_count"]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("values", type=Path, help="JSON object containing all template values")
    parser.add_argument("output", type=Path)
    parser.add_argument("--attachment", action="append", required=True, type=Path)
    parser.add_argument("--soffice", default="soffice", help="Path to the LibreOffice command")
    args = parser.parse_args()
    manifest = build_packet(args.template, json.loads(args.values.read_text(encoding="utf-8")),
                            args.attachment, args.output, soffice=args.soffice)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
