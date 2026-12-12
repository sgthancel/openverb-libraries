"""OpenVerb actions on a host-selected DXF drawing."""

from math import isfinite
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import ezdxf
from openverb import create_executor, load_library

from . import load_manifest


def coordinate(value):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError("expected an XYZ coordinate")
    if not all(type(item) in (int, float) and isfinite(item) for item in value):
        raise ValueError("XYZ coordinates must be finite numbers")
    return tuple(value)


class DrawingSession:
    """Hold edits in memory until the host requests export."""

    def __init__(self, source, destination):
        source = Path(source).resolve()
        self._destination = Path(destination).resolve()
        if source.suffix.lower() != ".dxf" or self._destination.suffix.lower() != ".dxf":
            raise ValueError("source and destination must be DXF files")
        if source == self._destination:
            raise ValueError("choose a separate output path")
        self._drawing = ezdxf.readfile(source)
        self._model = self._drawing.modelspace()
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "drawing.list_objects": self._list_objects,
            "drawing.draw_line": self._draw_line,
            "drawing.draw_polyline": self._draw_polyline,
            "drawing.draw_text": self._draw_text,
            "drawing.export_dxf": self._export_dxf,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict):
            return {"status": "error", "error_message": "expected an action object"}
        verb = action.get("verb")
        if not isinstance(verb, str) or not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a verb and parameter object"}
        return self._executor.execute(action)

    def _list_objects(self):
        return {"objects": [
            {"object_id": entity.dxf.handle, "type": entity.dxftype(), "layer": entity.dxf.layer}
            for entity in self._model
        ]}

    def _draw_line(self, start, end):
        start, end = coordinate(start), coordinate(end)
        if start == end:
            raise ValueError("line endpoints must differ")
        entity = self._model.add_line(start, end)
        return {"object_id": entity.dxf.handle}

    def _draw_polyline(self, points, closed=False):
        if not isinstance(points, list) or type(closed) is not bool:
            raise ValueError("expected a point array and boolean closed flag")
        vertices = [coordinate(point) for point in points]
        if closed and vertices and vertices[0] == vertices[-1]:
            vertices.pop()
        if len(set(vertices)) < (3 if closed else 2):
            raise ValueError("expected at least two distinct vertices, or three for a closed polyline")
        if len({z for _, _, z in vertices}) != 1:
            raise ValueError("polyline vertices must share an elevation")
        entity = self._model.add_polyline2d([(x, y) for x, y, _ in vertices], close=closed)
        entity.dxf.elevation = (0, 0, vertices[0][2])
        return {"object_id": entity.dxf.handle}

    def _draw_text(self, text, position, height):
        if not isinstance(text, str) or not text.strip() or not text.isprintable():
            raise ValueError("expected a nonempty single-line label")
        if type(height) not in (int, float) or not isfinite(height) or height <= 0:
            raise ValueError("text height must be a positive finite number")
        entity = self._model.add_text(text, dxfattribs={
            "insert": coordinate(position), "height": height,
        })
        return {"object_id": entity.dxf.handle}

    def _export_dxf(self):
        with NamedTemporaryFile(dir=self._destination.parent, suffix=".dxf", delete=False) as file:
            temporary = Path(file.name)
        try:
            self._drawing.saveas(temporary)
            if os.name == "nt":
                temporary.rename(self._destination)
            else:
                self._destination.hardlink_to(temporary)
        finally:
            temporary.unlink(missing_ok=True)
        return {"output": self._destination.name}
