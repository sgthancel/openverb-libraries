"""Read-only parcel lookup for local MassGIS TaxPar GeoJSON exports."""

import json
from pathlib import Path

from openverb import create_executor, load_library
from shapely import STRtree
from shapely.geometry import mapping, shape

from . import load_manifest


class ParcelSession:
    """Index a host-selected snapshot of assessor polygons."""

    def __init__(self, path, *, vintage):
        if not isinstance(vintage, str) or not vintage.strip():
            raise ValueError("A source vintage is required.")
        self._source = {"dataset": "MassGIS Property Tax Parcels", "vintage": vintage.strip(),
                        "crs": "OGC:CRS84"}
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if data.get("type") != "FeatureCollection" or "crs" in data:
            raise ValueError("Expected an RFC 7946 GeoJSON FeatureCollection in longitude/latitude.")
        self._rows = []
        self._geometries = []
        self._index = {}
        ids = set()
        for feature in data["features"]:
            properties = feature["properties"]
            if properties["POLY_TYPE"] not in ("TAX", "FEE"):
                continue
            town, map_id, loc_id = (properties[key] for key in ("TOWN_ID", "MAP_PAR_ID", "LOC_ID"))
            if type(town) is not int or town <= 0 or not all(
                isinstance(value, str) and value.strip() for value in (map_id, loc_id)
            ):
                raise ValueError("Tax parcels require TOWN_ID, MAP_PAR_ID, and LOC_ID.")
            if loc_id in ids:
                raise ValueError(f"Duplicate LOC_ID: {loc_id}")
            geometry = shape(feature["geometry"])
            if geometry.geom_type not in ("Polygon", "MultiPolygon") or geometry.is_empty or not geometry.is_valid:
                raise ValueError(f"Invalid parcel polygon: {loc_id}")
            west, south, east, north = geometry.bounds
            if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
                raise ValueError(f"Expected longitude/latitude coordinates: {loc_id}")
            ids.add(loc_id)
            self._index.setdefault((town, map_id), []).append(len(self._rows))
            self._rows.append({"town_id": town, "map_par_id": map_id, "loc_id": loc_id})
            self._geometries.append(geometry)
        if not self._rows:
            raise ValueError("The export contains no tax parcel polygons.")

        self._tree = STRtree(self._geometries)
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "parcel.lookup": self._lookup,
            "parcel.find_adjoining": self._adjoining,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _select(self, town_id, map_par_id):
        if type(town_id) is not int or town_id <= 0 or not isinstance(map_par_id, str) or not map_par_id.strip():
            raise ValueError("Expected a positive integer town ID and a nonempty map parcel ID.")
        matches = self._index.get((town_id, map_par_id), [])
        if not matches:
            raise ValueError("Parcel was not found in the supplied dataset.")
        if len(matches) > 1:
            raise ValueError("The town and map parcel ID match multiple parcels.")
        return matches[0]

    def _record(self, index):
        return {**self._rows[index], "geometry": mapping(self._geometries[index])}

    def _lookup(self, town_id, map_par_id):
        index = self._select(town_id, map_par_id)
        return {"parcel": self._record(index), "source": self._source.copy()}

    def _adjoining(self, town_id, map_par_id):
        index = self._select(town_id, map_par_id)
        geometry = self._geometries[index]
        groups = {"shared_boundary": [], "point_only": [], "overlaps": []}
        candidates = self._tree.query(geometry, predicate="intersects")
        for other in sorted(candidates, key=lambda candidate: self._rows[candidate]["loc_id"]):
            if other == index:
                continue
            neighbor = self._geometries[other]
            if not geometry.touches(neighbor):
                group = "overlaps"
            elif geometry.boundary.intersection(neighbor.boundary).length > 0:
                group = "shared_boundary"
            else:
                group = "point_only"
            groups[group].append(self._record(other))
        return {"parcel": self._record(index), **groups, "source": self._source.copy()}
