"""Read a snapshot of one host-selected Jupyter notebook."""

from pathlib import Path

import nbformat
from openverb import create_executor, load_library

from . import load_manifest


class NotebookSession:
    """Inspect cells and export saved plain-text results."""

    def __init__(self, source):
        self._notebook = nbformat.read(Path(source), as_version=4)
        nbformat.validate(self._notebook)
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "notebook.inspect": self._inspect,
            "cell.read": self._read,
            "output.export": self._export,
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

    def _cell(self, index):
        if type(index) is not int or not 0 <= index < len(self._notebook.cells):
            raise ValueError("expected a zero-based index of an existing cell")
        return self._notebook.cells[index]

    def _inspect(self):
        return {"cells": [
            {"index": index, "type": cell.cell_type, "output_count": len(cell.get("outputs", []))}
            for index, cell in enumerate(self._notebook.cells)
        ]}

    def _read(self, index):
        cell = self._cell(index)
        return {"index": index, "type": cell.cell_type, "source": cell.source}

    def _export(self, index):
        cell = self._cell(index)
        if cell.cell_type != "code":
            raise ValueError("saved outputs belong to code cells")
        outputs = []
        for position, output in enumerate(cell.outputs):
            if output.output_type == "stream":
                value = output.text
            else:
                value = output.get("data", {}).get("text/plain")
            if isinstance(value, str):
                outputs.append({"index": position, "type": output.output_type, "text": value})
        return {"outputs": outputs, "omitted_count": len(cell.outputs) - len(outputs)}
