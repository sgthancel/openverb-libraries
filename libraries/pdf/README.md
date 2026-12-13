# OpenVerb Pdf

OpenVerb actions for filling PDF forms and assembling PDF packets.

Create a `PdfSession(source, destination, attachments=())` with host-selected paths. Use `pdf.inspect_form` to list editable fields, `pdf.fill_form` with a `values` mapping to create an interactive copy, and `pdf.merge` to append supporting PDFs in order. To assemble a packet from a filled form, use the filled copy as the source of a new merge session.

The pilot supports flat, editable single-line AcroForm text fields with one widget per field. Supporting PDFs must be non-form documents. Encrypted documents, XFA forms, and editing PDFs with signature fields are outside this release's coverage. The adapter writes to a separate file and refuses to overwrite an existing destination.

Run the example from the workspace root:

```sh
python -m pip install "./libraries/pdf[demo]"
python libraries/pdf/examples/demo.py
```
