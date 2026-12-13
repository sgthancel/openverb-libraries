"""OpenVerb actions for local PDF forms and packets."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from openverb import create_executor, load_library
from pypdf import PdfReader, PdfWriter
from pypdf.constants import FieldDictionaryAttributes

from . import load_manifest


FLAGS = FieldDictionaryAttributes.FfBits
UNSUPPORTED_TEXT_FLAGS = (
    FLAGS.ReadOnly | FLAGS.Multiline | FLAGS.Password | FLAGS.FileSelect | FLAGS.Comb | FLAGS.RichText
)


def read_pdf(path):
    reader = PdfReader(path)
    if reader.is_encrypted:
        raise ValueError("encrypted PDFs are outside this adapter's coverage")
    return reader


def text_fields(reader):
    form = reader.root_object.get("/AcroForm")
    if form is None:
        return {}
    form = form.get_object()
    if "/XFA" in form:
        raise ValueError("XFA forms are outside this adapter's coverage")

    widgets = {}
    for page in reader.pages:
        for annotation in page.get("/Annots") or ():
            widget = annotation.get_object()
            if widget.get("/Subtype") == "/Widget":
                widgets.setdefault(widget.get("/T"), []).append(widget)

    fields = {}
    names = set()
    for reference in form.get("/Fields") or ():
        field = reference.get_object()
        name = field.get("/T")
        if name in names:
            raise ValueError(f"ambiguous form field: {name}")
        names.add(name)
        if (
            name and field.get("/FT") == "/Tx" and not field.get("/Kids")
            and not field.get("/Ff", 0) & UNSUPPORTED_TEXT_FLAGS
            and len(widgets.get(name, ())) == 1 and widgets[name][0] is field
        ):
            fields[str(name)] = field
    return fields


class PdfSession:
    """Bind PDF actions to paths selected by the host."""

    def __init__(self, source, destination, *, attachments=()):
        self._source = Path(source).resolve()
        self._destination = Path(destination).resolve()
        self._attachments = tuple(Path(path).resolve() for path in attachments)
        inputs = (self._source, *self._attachments)
        if any(path.suffix.lower() != ".pdf" for path in (*inputs, self._destination)):
            raise ValueError("source, attachments, and destination must be PDF files")
        if self._destination in inputs:
            raise ValueError("choose a separate output path")
        self._executor = create_executor(load_library(load_manifest()))
        self._executor.register("pdf.inspect_form", self._inspect_form)
        self._executor.register("pdf.fill_form", self._fill_form)
        self._executor.register("pdf.merge", self._merge)

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _inspect_form(self, params):
        if params:
            raise ValueError("pdf.inspect_form takes no parameters")
        fields = text_fields(read_pdf(self._source))
        return {"verb": "pdf.inspect_form", "status": "success", "data": {
            "fields": [{"name": name, "value": str(field.get("/V", ""))}
                       for name, field in fields.items()],
        }}

    def _fill_form(self, params):
        values = params["values"]
        if set(params) != {"values"} or not isinstance(values, dict) or not values or not all(
            isinstance(name, str) and isinstance(value, str) and (not value or value.isprintable())
            for name, value in values.items()
        ):
            raise ValueError("expected a nonempty object mapping field names to single-line strings")
        reader = read_pdf(self._source)
        self._check_signatures(reader)
        fields = text_fields(reader)
        unsupported = values.keys() - fields.keys()
        if unsupported:
            raise ValueError(f"unknown or unsupported text fields: {', '.join(sorted(unsupported))}")
        for name, value in values.items():
            max_length = fields[name].get("/MaxLen")
            if max_length is not None and len(value.encode("utf-16-le")) // 2 > max_length:
                raise ValueError(f"value exceeds the maximum field length: {name}")

        writer = PdfWriter(clone_from=reader)
        writer.update_page_form_field_values(None, values, auto_regenerate=False)
        self._write(writer)
        return {"verb": "pdf.fill_form", "status": "success", "data": {
            "output": self._destination.name, "fields": list(values),
        }}

    def _merge(self, params):
        if params or not self._attachments:
            raise ValueError("pdf.merge takes no parameters and needs host-selected attachments")
        source = read_pdf(self._source)
        self._check_signatures(source)
        form = source.root_object.get("/AcroForm")
        if form is not None and "/XFA" in form.get_object():
            raise ValueError("XFA forms are outside this adapter's coverage")
        writer = PdfWriter()
        writer.append(source)
        for path in self._attachments:
            attachment = read_pdf(path)
            if "/AcroForm" in attachment.root_object:
                raise ValueError(f"supporting PDFs must be non-form documents: {path.name}")
            writer.append(attachment)
        self._write(writer)
        return {"verb": "pdf.merge", "status": "success", "data": {
            "output": self._destination.name, "page_count": len(writer.pages),
        }}

    @staticmethod
    def _check_signatures(reader):
        if any(field.get("/FT") == "/Sig" for field in (reader.get_fields() or {}).values()):
            raise ValueError("PDFs with signature fields are outside this adapter's coverage")

    def _write(self, writer):
        with NamedTemporaryFile(dir=self._destination.parent, suffix=".pdf", delete=False) as file:
            temporary = Path(file.name)
        try:
            writer.write(temporary)
            if os.name == "nt":
                temporary.rename(self._destination)
            else:
                self._destination.hardlink_to(temporary)
        finally:
            temporary.unlink(missing_ok=True)
