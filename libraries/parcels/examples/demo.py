"""Run the installed package against a synthetic MassGIS-format export."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from shapely.geometry import MultiPolygon, box, mapping

from openverb_parcels import load_manifest
from openverb_parcels.geojson import ParcelSession
from openverb_parcels.massgis import open_massgis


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
        massgis = open_massgis(source, vintage="synthetic fixture")
        for row in features:
            row["id"] = row["properties"]["LOC_ID"]
            row["properties"] = {"lot_number": row["id"]}
        source.write_text(json.dumps({"type": "FeatureCollection", "features": features[:-2]}), encoding="utf-8")
        generic = ParcelSession(source, dataset="Generic parcels", vintage="synthetic fixture",
                                id_field="lot_number", include_feature=lambda row: row["id"] != "ignored")
        feature_ids = ParcelSession(source, dataset="Feature IDs", vintage="synthetic fixture")
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
        for session, dataset in ((massgis, "MassGIS Property Tax Parcels"),
                                 (generic, "Generic parcels"), (feature_ids, "Feature IDs")):
            def call(verb, parcel_id="subject"):
                return session.execute({"verb": verb, "params": {"parcel_id": parcel_id}})

            expected = {"dataset": dataset, "vintage": "synthetic fixture", "crs": "OGC:CRS84"}
            for verb, fields in contract.items():
                response = call(verb)
                assert response["status"] == "success" and response["verb"] == verb, response
                data = response["data"]
                assert set(data) == fields and data["source"] == expected
                assert data["parcel"]["geometry"]["type"] == "MultiPolygon"
                assert data == json.loads(json.dumps(data, allow_nan=False))
                assert data["parcel"]["parcel_id"] == "subject"
            neighbors = call("parcel.find_adjoining")["data"]
            assert [row["parcel_id"] for row in neighbors["point_only"]] == ["corner"]
            assert [row["parcel_id"] for row in neighbors["overlaps"]] == ["overlap"]
            expected_edges = ["edge", "ignored"] if session is feature_ids else ["edge"]
            assert [row["parcel_id"] for row in neighbors["shared_boundary"]] == expected_edges
            assert call("parcel.lookup", "missing")["status"] == "error"
    print("Verified generic and MassGIS adapters with the same lookup and adjacency verbs.")


if __name__ == "__main__":
    main()
