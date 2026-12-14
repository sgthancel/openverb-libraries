# Document packet example

Fill a local Word template, convert the filled copy with LibreOffice, and append PDF attachments in the order supplied. The example prints a JSON manifest with the input and output filenames and SHA-256 checksums, plus the packet page count.

Install LibreOffice Writer and make `soffice` available on your PATH. You can also pass its full path using `--soffice`.

```sh
python -m pip install openverb-documents==0.1.0 openverb-pdf==0.1.0
python examples/document-packets/build_packet.py template.docx values.json packet.pdf --attachment notes.pdf
```

Write placeholders such as `{{project}}` in the Word template, then supply a JSON object such as `{"project": "Bridge Review"}`. Include every template key. Supply trusted documents and non-form PDFs. The output path must be new. Redirect stdout to a separate JSON file if you want to keep the manifest.

Run `python examples/document-packets/demo.py` after installing `openverb-pdf[demo]==0.1.0` to exercise the sample end to end.
