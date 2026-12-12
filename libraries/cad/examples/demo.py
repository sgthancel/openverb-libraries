"""Execute and verify a local CAD drawing workflow."""

from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from ezdxf import units

from openverb_cad.dxf import DrawingSession


def main():
    with TemporaryDirectory() as directory:
        source = Path(directory) / "survey.dxf"
        destination = Path(directory) / "survey-annotated.dxf"
        drawing = ezdxf.new(units=units.MM)
        drawing.modelspace().add_line((0, 0), (100, 0))
        drawing.saveas(source)
        before = source.read_bytes()
        session = DrawingSession(source, destination)

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            if result["status"] != "success":
                raise RuntimeError(result)
            return result["data"]

        assert len(execute("drawing.list_objects")["objects"]) == 1
        boundary = execute("drawing.draw_polyline", points=[
            [0, 0, 0], [100, 0, 0], [100, 60, 0], [0, 60, 0],
        ], closed=True)
        line = execute("drawing.draw_line", start=[0, 0, 0], end=[100, 60, 0])
        label = execute("drawing.draw_text", text="Parcel A", position=[10, 10, 0], height=3)
        assert execute("drawing.export_dxf")["output"] == destination.name

        exported = ezdxf.readfile(destination)
        assert exported.units == units.MM
        outline = exported.entitydb[boundary["object_id"]]
        assert outline.is_closed
        assert [tuple(point) for point in outline.points()] == [
            (0, 0, 0), (100, 0, 0), (100, 60, 0), (0, 60, 0),
        ]
        assert tuple(exported.entitydb[line["object_id"]].dxf.end) == (100, 60, 0)
        assert exported.entitydb[label["object_id"]].dxf.text == "Parcel A"
        assert source.read_bytes() == before
        assert session.execute({"verb": "drawing.export_dxf"})["status"] == "error"
        print("Verified geometry, label, drawing units, and no-overwrite export.")


if __name__ == "__main__":
    main()
