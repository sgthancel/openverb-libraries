"""Verify the installed QTI exporter and the generated ZIP."""

from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile

from openverb_qti import load_manifest
from openverb_qti.export import QuizExportSession


def main():
    with TemporaryDirectory() as folder:
        destination = Path(folder) / "quiz.zip"
        session = QuizExportSession(destination)
        question = {"prompt": "Which label contains < & >?", "choices": ["A", "< & >"], "correct_index": 1}

        def export(questions):
            return session.execute({"verb": "quiz.export_qti",
                                    "params": {"title": "Review & practice", "questions": questions}})

        for invalid in ([], [{**question, "correct_index": 2}], [{**question, "prompt": "bad\x00value"}]):
            assert export(invalid)["status"] == "error"
            assert not destination.exists()
        response = export([question, {"prompt": "Two plus two?", "choices": ["4", "5"], "correct_index": 0}])
        assert response["status"] == "success", response
        definition, = load_manifest()["verbs"]
        assert definition["name"] == response["verb"]
        assert set(definition["returns"]) == set(response["data"])
        assert response["data"] == {"output": destination.name, "format": "qti-1.2", "question_count": 2}

        with ZipFile(destination) as archive:
            manifest = fromstring(archive.read("imsmanifest.xml"))
            cp = {"cp": "http://www.imsglobal.org/xsd/imscp_v1p1"}
            resource = manifest.find("cp:resources/cp:resource", cp)
            assert resource.get("type") == "imsqti_questestinterop_xmlv1p2"
            assessment_path = resource.find("cp:file", cp).get("href")
            assert set(archive.namelist()) == {"imsmanifest.xml", assessment_path}
            assert resource.get("href") == assessment_path
            quiz = fromstring(archive.read(assessment_path))
        ns = {"q": "http://www.imsglobal.org/xsd/ims_qtiasiv1p2"}
        assessment = quiz.find("q:assessment", ns)
        assert assessment.get("title") == "Review & practice"
        first, second = assessment.findall("q:section/q:item", ns)
        assert first.findtext("q:presentation/q:material/q:mattext", namespaces=ns) == question["prompt"]
        for item, expected in [(first, 1), (second, 0)]:
            selection = item.find("q:presentation/q:response_lid", ns)
            assert selection.get("rcardinality") == "Single"
            labels = selection.findall("q:render_choice/q:response_label", ns)
            answer = item.find("q:resprocessing/q:respcondition/q:conditionvar/q:varequal", ns)
            assert answer.get("respident") == selection.get("ident")
            assert answer.text == labels[expected].get("ident")
            assert item.findtext("q:resprocessing/q:respcondition/q:setvar", namespaces=ns) == "1"
        assert first.findtext(".//q:response_label[2]/q:material/q:mattext", namespaces=ns) == "< & >"
        previous = destination.read_bytes()
        assert export([question])["status"] == "error"
        assert destination.read_bytes() == previous
    print("Verified QTI ZIP structure, XML escaping, correct answer references, scoring, and no-overwrite export.")


if __name__ == "__main__":
    main()
