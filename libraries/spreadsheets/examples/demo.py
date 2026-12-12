"""Run a complete spreadsheet workflow with a temporary workbook."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook

from openverb_spreadsheets import WorkbookSession


with TemporaryDirectory() as directory:
    source = Path(directory) / "tracker.xlsx"
    destination = Path(directory) / "tracker-updated.xlsx"
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Projects"
    worksheet.append(["Project", "Status"])
    worksheet.append(["Bridge review", "Pending"])
    workbook.save(source)
    workbook.close()

    session = WorkbookSession(source, destination)

    def run(verb, params, **approval):
        result = session.execute({"verb": verb, "params": params}, **approval)
        print(json.dumps(result, indent=2))
        if result["status"] == "error":
            raise RuntimeError(result["error_message"])
        return result

    run("workbook.list_sheets", {})
    run("sheet.read_range", {"sheet": "Projects", "range": "A1:B2"})
    preview = run("sheet.preview_update", {
        "sheet": "Projects", "range": "B2", "values": [["Ready"]],
    })
    preview_id = preview["data"]["preview_id"]
    hold = run("sheet.apply_update", {"preview_id": preview_id})
    assert hold["status"] == "needs_confirmation"
    # Here the demo host approves its own known example. A real host asks its user.
    run("sheet.apply_update", {"preview_id": preview_id}, approved_preview_id=preview_id)
    assert destination.is_file()
