"""Verify the packaged notebook actions using a saved analysis result."""

from pathlib import Path
from tempfile import TemporaryDirectory

from nbformat import v4, write

from openverb_notebooks import load_manifest
from openverb_notebooks.jupyter import NotebookSession


def main():
    notebook = v4.new_notebook(cells=[
        v4.new_markdown_cell("# Monthly report"),
        v4.new_code_cell("raise RuntimeError('This source must never run')", outputs=[
            v4.new_output("stream", name="stdout", text="Total: 42\n"),
            v4.new_output("display_data", data={"text/html": "<b>42</b>"}),
            v4.new_output("execute_result", execution_count=1, data={"text/plain": "42"}),
        ]),
        v4.new_code_cell("2 + 2"),
    ])
    contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
    covered = set()
    with TemporaryDirectory() as directory:
        path = Path(directory) / "report.ipynb"
        write(notebook, path)
        original = path.read_bytes()
        session = NotebookSession(path)

        def run(name, **params):
            return session.execute({"verb": name, "params": params})

        def success(name, **params):
            result = run(name, **params)
            assert result["status"] == "success" and result["verb"] == name, result
            assert set(result["data"]) == contract[name]
            covered.add(name)
            return result["data"]

        assert success("notebook.inspect") == {"cells": [
            {"index": 0, "type": "markdown", "output_count": 0},
            {"index": 1, "type": "code", "output_count": 3},
            {"index": 2, "type": "code", "output_count": 0},
        ]}
        assert success("cell.read", index=0) == {"index": 0, "type": "markdown", "source": "# Monthly report"}
        assert success("output.export", index=1) == {"outputs": [
            {"index": 0, "type": "stream", "text": "Total: 42\n"},
            {"index": 2, "type": "execute_result", "text": "42"},
        ], "omitted_count": 1}
        assert success("output.export", index=2) == {"outputs": [], "omitted_count": 0}
        assert run("output.export", index=0)["status"] == "error"
        assert run("cell.read", index=-1)["status"] == "error"
        assert run("cell.read", index=1.5)["status"] == "error"
        assert run("cell.run", index=1)["status"] == "error"
        assert path.read_bytes() == original
    assert covered == set(contract)
    print("Verified notebook inspection, cell reads, and export of saved text without execution.")


if __name__ == "__main__":
    main()
