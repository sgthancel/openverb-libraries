"""OpenVerb actions on a host-selected DOCX template."""

from bisect import bisect_right
from collections import Counter
from itertools import accumulate, groupby
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from openverb import create_executor, load_library

from . import load_manifest


KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
PLACEHOLDER = re.compile(r"\{\{\s*(" + KEY.pattern + r")\s*\}\}")
TEXT_RUN_CHILDREN = {qn("w:rPr"), qn("w:t")}


def paragraphs(container):
    for block in container.iter_inner_content():
        if isinstance(block, Paragraph):
            yield block
            continue

        seen_cells = set()
        for row in block.rows:
            for cell in row.cells:
                if cell._tc not in seen_cells:
                    seen_cells.add(cell._tc)
                    yield from paragraphs(cell)


def plain_text_run(item):
    return isinstance(item, Run) and all(child.tag in TEXT_RUN_CHILDREN for child in item._element)


def text_groups(document):
    for paragraph in paragraphs(document):
        for plain, items in groupby(paragraph.iter_inner_content(), key=plain_text_run):
            if plain:
                runs = [item for item in items if item.text]
                yield runs, "".join(run.text for run in runs)


def replace_matches(runs, matches, values):
    starts = list(accumulate((len(run.text) for run in runs), initial=0))
    # Work backwards so offsets of earlier placeholders stay valid.
    for match in reversed(matches):
        first = bisect_right(starts, match.start()) - 1
        last = bisect_right(starts, match.end() - 1) - 1
        prefix = runs[first].text[:match.start() - starts[first]]
        suffix = runs[last].text[match.end() - starts[last]:]
        replacement = prefix + values[match.group(1)]
        if first == last:
            runs[first].text = replacement + suffix
        else:
            runs[first].text = replacement
            for run in runs[first + 1:last]:
                run.text = ""
            runs[last].text = suffix


class TemplateSession:
    """Inspect or fill a local template using paths selected by the host."""

    def __init__(self, source, destination):
        self._source = Path(source).resolve()
        self._destination = Path(destination).resolve()
        if self._source.suffix.lower() != ".docx" or self._destination.suffix.lower() != ".docx":
            raise ValueError("source and destination must be DOCX files")
        if self._source == self._destination:
            raise ValueError("choose a separate output path")
        self._executor = create_executor(load_library(load_manifest()))
        self._executor.register("template.inspect", self._inspect)
        self._executor.register("template.fill", self._fill)

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _inspect(self, params):
        if params:
            raise ValueError("template.inspect takes no parameters")
        document = Document(self._source)
        keys = dict.fromkeys(match.group(1) for _, text in text_groups(document)
                             for match in PLACEHOLDER.finditer(text))
        return {"verb": "template.inspect", "status": "success", "data": {"placeholders": list(keys)}}

    def _fill(self, params):
        values = params["values"]
        if set(params) != {"values"} or not isinstance(values, dict) or not all(
            isinstance(key, str) and KEY.fullmatch(key) and isinstance(value, str)
            for key, value in values.items()
        ):
            raise ValueError("expected only values, an object mapping placeholder keys to strings")

        document = Document(self._source)
        replacements = Counter()
        unresolved = {}
        for runs, text in text_groups(document):
            matches = []
            for match in PLACEHOLDER.finditer(text):
                key = match.group(1)
                if key in values:
                    replacements[key] += 1
                    matches.append(match)
                else:
                    unresolved[key] = None
            replace_matches(runs, matches, values)

        with NamedTemporaryFile(dir=self._destination.parent, suffix=".docx", delete=False) as file:
            temporary = Path(file.name)
        try:
            document.save(temporary)
            if os.name == "nt":
                temporary.rename(self._destination)
            else:
                self._destination.hardlink_to(temporary)
        finally:
            temporary.unlink(missing_ok=True)

        return {"verb": "template.fill", "status": "success", "data": {
            "output": self._destination.name,
            "replacements": dict(replacements),
            "unresolved": list(unresolved),
        }}
