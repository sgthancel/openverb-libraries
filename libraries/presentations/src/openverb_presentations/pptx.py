"""OpenVerb actions on a host-selected PowerPoint template."""

from bisect import bisect_right
from collections import Counter
from itertools import accumulate
from math import isfinite
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from openverb import create_executor, load_library
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from . import load_manifest


KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
PLACEHOLDER = re.compile(r"\{\{\s*(" + KEY.pattern + r")\s*\}\}")


def _text_frames(shapes):
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _text_frames(shape.shapes)
        elif shape.has_text_frame:
            yield shape.text_frame
        elif shape.has_table:
            for cell in shape.table.iter_cells():
                if not cell.is_spanned:
                    yield cell.text_frame


def _run_groups(paragraph):
    group = []
    previous = None
    for run in paragraph.runs:
        linked = run.hyperlink.address is not None
        # Break at non-run XML elements such as soft line breaks and fields.
        if group and (linked or previous.getnext() is not run._r):
            yield group
            group = []
        if not linked:
            group.append(run)
        previous = run._r
    if group:
        yield group


def _text_groups(presentation):
    for slide in presentation.slides:
        for frame in _text_frames(slide.shapes):
            for paragraph in frame.paragraphs:
                for runs in _run_groups(paragraph):
                    nonempty = [run for run in runs if run.text]
                    if nonempty:
                        yield nonempty, "".join(run.text for run in nonempty)


def _replace(runs, matches, values):
    starts = list(accumulate((len(run.text) for run in runs), initial=0))
    # Replacing from right to left keeps the offsets of earlier matches valid.
    for match in reversed(matches):
        first = bisect_right(starts, match.start()) - 1
        last = bisect_right(starts, match.end() - 1) - 1
        left = runs[first].text[:match.start() - starts[first]]
        right = runs[last].text[match.end() - starts[last]:]
        replacement = left + str(values[match.group(1)])
        if first == last:
            runs[first].text = replacement + right
        else:
            runs[first].text = replacement
            for run in runs[first + 1:last]:
                run.text = ""
            runs[last].text = right


def _valid_value(value):
    return (
        isinstance(value, str) and (not value or value.isprintable())
        or type(value) is int
        or type(value) is float and isfinite(value)
    )


class PresentationSession:
    """Inspect and fill a presentation with paths selected by the host."""

    def __init__(self, source, destination):
        self._source = Path(source).resolve()
        self._destination = Path(destination).resolve()
        if self._source.suffix.lower() != ".pptx" or self._destination.suffix.lower() != ".pptx":
            raise ValueError("source and destination must be PPTX files")
        if self._source == self._destination:
            raise ValueError("choose a separate output path")
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "slide.list": self._slides,
            "deck.inspect_template": self._inspect,
            "deck.fill_template": self._fill,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _slides(self):
        presentation = Presentation(self._source)
        slides = []
        for position, slide in enumerate(presentation.slides, start=1):
            title = slide.shapes.title
            slides.append({"slide_id": slide.slide_id, "position": position,
                           "title": title.text if title is not None else ""})
        return {"slides": slides}

    def _inspect(self):
        presentation = Presentation(self._source)
        keys = dict.fromkeys(match.group(1) for _, text in _text_groups(presentation)
                             for match in PLACEHOLDER.finditer(text))
        return {"placeholders": list(keys)}

    def _fill(self, values):
        if not isinstance(values, dict) or not all(
            isinstance(key, str) and KEY.fullmatch(key) and _valid_value(value)
            for key, value in values.items()
        ):
            raise ValueError("expected a mapping of placeholder keys to single-line text or finite numbers")

        presentation = Presentation(self._source)
        replacements = Counter()
        unresolved = {}
        for runs, text in _text_groups(presentation):
            matches = []
            for match in PLACEHOLDER.finditer(text):
                key = match.group(1)
                if key in values:
                    replacements[key] += 1
                    matches.append(match)
                else:
                    unresolved[key] = None
            _replace(runs, matches, values)

        with NamedTemporaryFile(dir=self._destination.parent, suffix=".pptx", delete=False) as file:
            temporary = Path(file.name)
        try:
            presentation.save(temporary)
            if os.name == "nt":
                temporary.rename(self._destination)
            else:
                self._destination.hardlink_to(temporary)
        finally:
            temporary.unlink(missing_ok=True)
        return {"output": self._destination.name, "replacements": dict(replacements),
                "unresolved": list(unresolved)}
