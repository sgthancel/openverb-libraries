"""Execute and verify a local CAD drawing workflow."""

from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from ezdxf import units

from openverb_cad import load_manifest
from openverb_cad.dxf import DrawingSession


def main():
    with TemporaryDirectory() as directory:
        source = Path(directory) / "survey.dxf"
        destination = Path(directory) / "survey-annotated.dxf"
        drawing = ezdxf.new(units=units.MM)
        original = drawing.modelspace().add_line((0, 0), (100, 0), dxfattribs={"layer": "Survey"})
        drawing.saveas(source)
        before = source.read_bytes()
        session = DrawingSession(source, destination)
        manifest = {verb["name"]: verb for verb in load_manifest()["verbs"]}
        exercised = set()

        def execute(verb, expected_types, **params):
            result = session.execute({"verb": verb, "params": params})
            if result["status"] != "success":
                raise RuntimeError(result)
            assert set(result) == {"verb", "status", "data"}
            assert result["verb"] == verb
            assert {key: spec["type"] for key, spec in manifest[verb]["returns"].items()} == expected_types
            assert set(result["data"]) == set(expected_types)
            exercised.add(verb)
            return result["data"]

        assert execute("drawing.list_objects", {"objects": "array<object>"})["objects"] == [
            {"object_id": original.dxf.handle, "type": "LINE", "layer": "Survey"},
        ]
        object_id = {"object_id": "string"}
        boundary = execute("drawing.draw_polyline", object_id, points=[
            [0, 0, 0], [100, 0, 0], [100, 60, 0], [0, 60, 0],
        ], closed=True)
        line = execute("drawing.draw_line", object_id, start=[0, 0, 0], end=[100, 60, 0])
        label = execute("drawing.draw_text", object_id, text="Parcel A", position=[10, 10, 0], height=3)
        handles = [result["object_id"] for result in (boundary, line, label)]
        assert all(isinstance(handle, str) and handle for handle in handles)
        assert len(set(handles)) == 3

        for verb, params, message in [
            ("drawing.rotate_object", {}, "Unknown verb"),
            ("drawing.draw_line", {"start": [0, 0, 0]}, "Missing required param: end"),
            ("drawing.draw_line", {"start": [0, 0, 0], "end": [0, 0, 0]}, "endpoints must differ"),
            ("drawing.draw_polyline", {"points": [[0, 0, 0], [1, 1, 1]]}, "share an elevation"),
            ("drawing.draw_text", {"text": "Parcel A", "position": [0, 0, 0], "height": 0}, "positive finite"),
        ]:
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error" and message in result["error_message"], result

        assert not destination.exists()
        assert execute("drawing.export_dxf", {"output": "string"})["output"] == destination.name
        assert exercised == set(manifest)

        exported = ezdxf.readfile(destination)
        assert exported.units == units.MM
        assert len(exported.modelspace()) == 4
        assert tuple(exported.entitydb[original.dxf.handle].dxf.end) == (100, 0, 0)
        outline = exported.entitydb[boundary["object_id"]]
        assert outline.is_closed
        assert [tuple(point) for point in outline.points()] == [
            (0, 0, 0), (100, 0, 0), (100, 60, 0), (0, 60, 0),
        ]
        assert tuple(exported.entitydb[line["object_id"]].dxf.end) == (100, 60, 0)
        assert tuple(exported.entitydb[line["object_id"]].dxf.start) == (0, 0, 0)
        text = exported.entitydb[label["object_id"]]
        assert text.dxf.text == "Parcel A"
        assert tuple(text.dxf.insert) == (10, 10, 0)
        assert text.dxf.height == 3
        assert source.read_bytes() == before
        exported_bytes = destination.read_bytes()
        assert session.execute({"verb": "drawing.export_dxf"})["status"] == "error"
        assert destination.read_bytes() == exported_bytes
        print("Verified geometry, label, drawing units, and no-overwrite export.")


if __name__ == "__main__":
    main()
