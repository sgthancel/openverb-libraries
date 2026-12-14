"""Run the installed package against a synthetic MassGIS-format export."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from shapely.geometry import MultiPolygon, box, mapping

from openverb_parcels import load_manifest
from openverb_parcels.massgis import ParcelSession


def feature(loc_id, geometry, town=1, map_id=None, kind="TAX"):
    return {"type": "Feature", "geometry": mapping(geometry), "properties": {
        "TOWN_ID": town, "MAP_PAR_ID": map_id or loc_id, "LOC_ID": loc_id, "POLY_TYPE": kind,
    }}


def main():
    features = [
        feature("subject", MultiPolygon([box(-72, 42, -71, 43), box(-70, 42, -69, 43)])),
        feature("edge", box(-71, 42, -70, 43), town=2, map_id="subject", kind="FEE"),
        feature("corner", box(-69, 43, -68, 44)),
        feature("overlap", box(-71.5, 42.5, -70.5, 43.5)),
        feature("distant", box(-75, 40, -74, 41)),
        feature("ignored", box(-73, 42, -72, 43), kind="ROW"),
        feature("duplicate-a", box(-75, 41, -74, 42), map_id="duplicate"),
        feature("duplicate-b", box(-75, 42, -74, 43), map_id="duplicate"),
    ]
    with TemporaryDirectory() as directory:
        source = Path(directory) / "taxpar.geojson"
        source.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
        session = ParcelSession(source, vintage="synthetic fixture")

        def call(verb, map_id="subject", town=1):
            return session.execute({"verb": verb, "params": {"town_id": town, "map_par_id": map_id}})

        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
        expected = {"dataset": "MassGIS Property Tax Parcels", "vintage": "synthetic fixture",
                    "crs": "OGC:CRS84"}
        for verb, fields in contract.items():
            response = call(verb)
            assert response["status"] == "success" and response["verb"] == verb, response
            data = response["data"]
            assert set(data) == fields and data["source"] == expected
            assert data["parcel"]["geometry"]["type"] == "MultiPolygon"
        neighbors = call("parcel.find_adjoining")["data"]
        for group, match in (("shared_boundary", "edge"), ("point_only", "corner"), ("overlaps", "overlap")):
            assert [entry["loc_id"] for entry in neighbors[group]] == [match]
        assert call("parcel.lookup", town=2)["data"]["parcel"]["loc_id"] == "edge"
        for map_id in ("duplicate", "missing"):
            assert call("parcel.lookup", map_id)["status"] == "error"
        assert call("parcel.lookup", town=1.5)["status"] == "error"
    print("Verified municipality lookup, ambiguity, provenance, and multipart parcel adjacency.")


if __name__ == "__main__":
    main()
