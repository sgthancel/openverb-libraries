"""Read-only parcel lookup for host-selected GeoJSON datasets."""

import json
from pathlib import Path

from openverb import create_executor, load_library
from shapely import STRtree
from shapely.geometry import mapping, shape

from . import load_manifest


class ParcelSession:
    """Index a host-selected snapshot of assessor polygons."""

    def __init__(self, path, *, dataset, vintage, id_field=None, include_feature=None):
        if not all(isinstance(value, str) and value.strip() for value in (dataset, vintage)):
            raise ValueError("A dataset name and source vintage are required.")
        if id_field is not None and (not isinstance(id_field, str) or not id_field.strip()):
            raise ValueError("Expected an ID property name.")
        self._source = {"dataset": dataset.strip(), "vintage": vintage.strip(), "crs": "OGC:CRS84"}

        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if data.get("type") != "FeatureCollection" or "crs" in data:
            raise ValueError("Expected an RFC 7946 GeoJSON FeatureCollection in longitude/latitude.")
        self._ids = []
        self._geometries = []
        self._index = {}
        for feature in data["features"]:
            if include_feature is not None and not include_feature(feature):
                continue
            value = feature.get("id") if id_field is None else (feature.get("properties") or {}).get(id_field)
            if type(value) is int:
                value = str(value)
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Each included feature needs a nonempty string or integer parcel ID.")
            if value in self._index:
                raise ValueError(f"Duplicate parcel ID: {value}")
            geometry = shape(feature["geometry"])
            if geometry.geom_type not in ("Polygon", "MultiPolygon") or geometry.is_empty or not geometry.is_valid:
                raise ValueError(f"Invalid parcel polygon: {value}")
            west, south, east, north = geometry.bounds
            if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
                raise ValueError(f"Expected longitude/latitude coordinates: {value}")
            self._index[value] = len(self._ids)
            self._ids.append(value)
            self._geometries.append(geometry)
        if not self._ids:
            raise ValueError("The dataset contains no included parcel polygons.")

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

    def _select(self, parcel_id):
        if not isinstance(parcel_id, str) or not parcel_id.strip():
            raise ValueError("Expected a nonempty parcel ID.")
        if parcel_id not in self._index:
            raise ValueError("Parcel was not found in the supplied dataset.")
        return self._index[parcel_id]

    def _record(self, index):
        # Shapely returns coordinate tuples; GeoJSON uses JSON arrays.
        geometry = json.loads(json.dumps(mapping(self._geometries[index]), allow_nan=False))
        return {"parcel_id": self._ids[index], "geometry": geometry}

    def _lookup(self, parcel_id):
        index = self._select(parcel_id)
        return {"parcel": self._record(index), "source": self._source.copy()}

    def _adjoining(self, parcel_id):
        index = self._select(parcel_id)
        geometry = self._geometries[index]
        groups = {"shared_boundary": [], "point_only": [], "overlaps": []}
        candidates = self._tree.query(geometry, predicate="intersects")
        for other in sorted(candidates, key=lambda candidate: self._ids[candidate]):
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
