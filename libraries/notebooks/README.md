# OpenVerb Notebooks

`openverb-notebooks` reads a host-selected Jupyter `.ipynb` file through the Python OpenVerb executor and Jupyter's `nbformat`. This pilot reads a snapshot and returns data in the action response. Editing cells and running kernels are future adapter capabilities.

| Verb | Behavior |
| --- | --- |
| `notebook.inspect` | List cell indices, types, and saved output counts. |
| `cell.read` | Return the source of a cell at a zero-based index. |
| `output.export` | Return saved stream text and plain-text display data for one code cell. The omitted count covers saved output entries without a plain-text representation or stream text. |

```python
from openverb_notebooks.jupyter import NotebookSession

session = NotebookSession("report.ipynb")
result = session.execute({"verb": "notebook.inspect", "params": {}})
```
