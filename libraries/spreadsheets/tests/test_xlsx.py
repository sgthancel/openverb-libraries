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

    def test_workbook_session_conforms_to_manifest(self):
        workbook = load_workbook(self.source)
        workbook.active["B1"] = "=1+2"
        workbook.active["A2"] = 42
        workbook.create_sheet("Other")
        workbook.save(self.source)
        workbook.close()
        source_bytes = self.source.read_bytes()
        manifest = {verb["name"]: verb for verb in load_manifest()["verbs"]}
        checked = set()

        def check(verb, result, expected_data, expected_types):
            with self.subTest(verb=verb):
                self.assertEqual(result, {"verb": verb, "status": "success", "data": expected_data})
                self.assertEqual(
                    {key: field["type"] for key, field in manifest[verb]["returns"].items()},
                    expected_types,
                )
                json.dumps(result, allow_nan=False)
                checked.add(verb)

        check(
            "workbook.list_sheets", self.run_action("workbook.list_sheets"),
            {"sheets": ["Sheet", "Other"]}, {"sheets": "array<string>"},
        )
        check(
            "sheet.read_range", self.run_action("sheet.read_range", {"sheet": "Sheet", "range": "A1:B2"}),
            {"sheet": "Sheet", "range": "A1:B2", "values": [["Before", "=1+2"], [42, None]]},
            {"sheet": "string", "range": "string", "values": "array<array>"},
        )
        update = {"sheet": "Sheet", "range": "A1:A2", "values": [["After"], [7]]}
        preview = self.run_action("sheet.preview_update", update)
        self.assertEqual(preview["status"], "success", preview)
        preview_id = preview["data"]["preview_id"]
        self.assertIsInstance(preview_id, str)
        self.assertTrue(preview_id)
        changes = [
            {"cell": "A1", "before": "Before", "after": "After"},
            {"cell": "A2", "before": 42, "after": 7},
        ]
        preview_data = {"preview_id": preview_id, "sheet": "Sheet", "changes": changes}
        preview_types = {"preview_id": "string", "sheet": "string", "changes": "array<object>"}
        check("sheet.preview_update", preview, preview_data, preview_types)
        apply_params = {"preview_id": preview_id}
        self.assertEqual(self.run_action("sheet.apply_update", apply_params), {
            "verb": "sheet.apply_update", "status": "needs_confirmation", "data": {"preview_id": preview_id},
        })
        self.assertFalse(self.target.exists())
        check(
            "sheet.apply_update", self.run_action("sheet.apply_update", apply_params, approved_preview_id=preview_id),
            {**preview_data, "output": self.target.name}, {**preview_types, "output": "string"},
        )
        self.assertEqual(set(manifest), checked)
        self.assertEqual(self.source.read_bytes(), source_bytes)
        output = load_workbook(self.target)
        self.addCleanup(output.close)
        self.assertEqual(output.sheetnames, ["Sheet", "Other"])
        self.assertEqual(list(output["Sheet"].values), [("After", "=1+2"), (7, None)])

    def test_unsupported_verb_and_invalid_inputs_are_rejected(self):
        for verb, params, message in [
            ("sheet.delete", {"sheet": "Sheet"}, "Unknown verb"),
            ("sheet.read_range", {"sheet": "Sheet"}, "Missing required param: range"),
            ("sheet.preview_update", {"sheet": "Sheet", "range": "A1:B1", "values": [[1]]}, "range width"),
        ]:
            with self.subTest(verb=verb):
                result = self.run_action(verb, params)
                self.assertEqual(result["status"], "error")
                self.assertIn(message, result["error_message"])
        self.assertFalse(self.target.exists())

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
