"""Write a plain-text single-answer QTI 1.2 quiz package."""

from os import link, name
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from openverb import create_executor, load_library

from . import load_manifest


QTI = "http://www.imsglobal.org/xsd/ims_qtiasiv1p2"
CP = "http://www.imsglobal.org/xsd/imscp_v1p1"
INVALID_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or INVALID_XML.search(value):
        raise ValueError(f"{label} must contain 1 to {limit} valid XML characters.")
    return value


def _quiz(title, questions):
    _text(title, "Quiz title", 200)
    if not isinstance(questions, list) or not 1 <= len(questions) <= 200:
        raise ValueError("Provide 1 to 200 questions.")
    for position, question in enumerate(questions, 1):
        if not isinstance(question, dict) or set(question) != {"prompt", "choices", "correct_index"}:
            raise ValueError(f"Question {position} needs prompt, choices, and correct_index.")
        _text(question["prompt"], f"Question {position} prompt", 5000)
        choices = question["choices"]
        if not isinstance(choices, list) or not 2 <= len(choices) <= 12:
            raise ValueError(f"Question {position} requires 2 to 12 choices.")
        for choice in choices:
            _text(choice, f"Question {position} choice", 2000)
        index = question["correct_index"]
        if type(index) is not int or not 0 <= index < len(choices):
            raise ValueError(f"Question {position} has an invalid correct_index.")


def _material(parent, value):
    material = SubElement(parent, "material")
    SubElement(material, "mattext", texttype="text/plain").text = value


def _assessment(quiz_id, title, questions):
    root = Element("questestinterop", xmlns=QTI)
    assessment = SubElement(root, "assessment", ident=quiz_id, title=title)
    section = SubElement(assessment, "section", ident=f"{quiz_id}_section")
    for number, question in enumerate(questions, 1):
        item_id = f"{quiz_id}_q{number}"
        response_id = f"{item_id}_response"
        item = SubElement(section, "item", ident=item_id, title=f"Question {number}")
        presentation = SubElement(item, "presentation")
        _material(presentation, question["prompt"])
        response = SubElement(presentation, "response_lid", ident=response_id, rcardinality="Single")
        choice_block = SubElement(response, "render_choice", shuffle="No")
        for index, choice in enumerate(question["choices"]):
            _material(SubElement(choice_block, "response_label", ident=f"{item_id}_a{index}"), choice)
        processing = SubElement(item, "resprocessing")
        outcomes = SubElement(processing, "outcomes")
        SubElement(outcomes, "decvar", varname="SCORE", vartype="Integer", defaultval="0", minvalue="0", maxvalue="1")
        condition = SubElement(processing, "respcondition", attrib={"continue": "No"})
        test = SubElement(condition, "conditionvar")
        SubElement(test, "varequal", respident=response_id).text = f"{item_id}_a{question['correct_index']}"
        SubElement(condition, "setvar", varname="SCORE", action="Set").text = "1"
    return root


def _manifest(quiz_id, resource_path):
    root = Element("manifest", identifier=f"{quiz_id}_manifest", xmlns=CP)
    SubElement(root, "organizations")
    resources = SubElement(root, "resources")
    resource = SubElement(resources, "resource", identifier=quiz_id,
                          type="imsqti_questestinterop_xmlv1p2", href=resource_path)
    SubElement(resource, "file", href=resource_path)
    return root


class QuizExportSession:
    """Export a quiz at a destination chosen by the host."""

    def __init__(self, destination):
        self._destination = Path(destination).absolute()
        if self._destination.suffix.lower() != ".zip":
            raise ValueError("Expected a ZIP output path.")
        self._executor = create_executor(load_library(load_manifest()))
        self._executor.register("quiz.export_qti", self._export)

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _export(self, params):
        if set(params) != {"title", "questions"}:
            raise ValueError("Supply only the quiz title and questions.")
        title = params["title"]
        questions = params["questions"]
        _quiz(title, questions)
        quiz_id = f"quiz_{uuid4().hex}"
        path = f"{quiz_id}/assessment.xml"
        package = {
            "imsmanifest.xml": _manifest(quiz_id, path),
            path: _assessment(quiz_id, title, questions),
        }

        with NamedTemporaryFile(dir=self._destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
                for entry, xml in package.items():
                    archive.writestr(entry, tostring(xml, encoding="utf-8", xml_declaration=True))
            if name == "nt":
                temporary.rename(self._destination)
            else:
                link(temporary, self._destination)
        finally:
            temporary.unlink(missing_ok=True)

        return {"verb": "quiz.export_qti", "status": "success", "data": {
            "output": self._destination.name, "format": "qti-1.2", "question_count": len(questions),
        }}
