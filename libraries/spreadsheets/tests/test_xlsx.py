import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook, load_workbook

from openverb_spreadsheets import WorkbookSession, load_manifest


class WorkbookTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "source.xlsx"
        self.target = Path(directory.name) / "target.xlsx"
        workbook = Workbook()
        workbook.active["A1"] = "Before"
        workbook.save(self.source)
        workbook.close()
        self.session = WorkbookSession(self.source, self.target)

    def run_action(self, verb, params=None, **approval):
        return self.session.execute({"verb": verb, "params": params or {}}, **approval)

    def preview(self, value="After"):
        return self.run_action("sheet.preview_update", {
            "sheet": "Sheet", "range": "A1", "values": [[value]],
        })["data"]["preview_id"]

    def test_manifest_verbs_have_handlers(self):
        results = {
            "workbook.list_sheets": self.run_action("workbook.list_sheets"),
            "sheet.read_range": self.run_action("sheet.read_range", {"sheet": "Sheet", "range": "A1"}),
            "sheet.preview_update": self.run_action("sheet.preview_update", {
                "sheet": "Sheet", "range": "A1", "values": [["After"]],
            }),
        }
        self.assertEqual(set(results) | {"sheet.apply_update"}, {v["name"] for v in load_manifest()["verbs"]})
        self.assertTrue(all(result["status"] == "success" for result in results.values()))
        json.dumps(results, allow_nan=False)

    def test_only_host_can_approve_exact_preview(self):
        preview_id, other_id = self.preview(), self.preview("Other")
        params = {"preview_id": preview_id}
        hold = self.run_action("sheet.apply_update", params, approved_preview_id=other_id)
        self.assertEqual(hold["status"], "needs_confirmation")
        self.assertFalse(self.target.exists())
        result = self.run_action("sheet.apply_update", params, approved_preview_id=preview_id)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["data"]["changes"], [{"cell": "A1", "before": "Before", "after": "After"}])
        self.assertEqual(self.run_action("sheet.apply_update", params)["status"], "error")
        for path, expected in [(self.source, "Before"), (self.target, "After")]:
            workbook = load_workbook(path)
            self.addCleanup(workbook.close)
            self.assertEqual(workbook.active["A1"].value, expected)

    def test_stale_preview_is_rejected(self):
        preview_id = self.preview()
        workbook = load_workbook(self.source)
        workbook.active["A1"] = "Updated elsewhere"
        workbook.save(self.source)
        workbook.close()

        result = self.run_action("sheet.apply_update", {"preview_id": preview_id}, approved_preview_id=preview_id)
        self.assertIn("changed since preview", result["error_message"])
        self.assertFalse(self.target.exists())

    def test_existing_destination_survives(self):
        self.target.write_bytes(b"existing content")
        preview_id = self.preview()
        result = self.run_action("sheet.apply_update", {"preview_id": preview_id}, approved_preview_id=preview_id)
        self.assertEqual(result["status"], "error")
        self.assertEqual(self.target.read_bytes(), b"existing content")

    def test_formula_like_update_is_stored_as_text(self):
        preview_id = self.preview("=1+2")
        result = self.run_action("sheet.apply_update", {"preview_id": preview_id}, approved_preview_id=preview_id)
        self.assertEqual(result["status"], "success")
        workbook = load_workbook(self.target)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook.active["A1"].value, "=1+2")
        self.assertEqual(workbook.active["A1"].data_type, "s")


if __name__ == "__main__":
    unittest.main()
