"""MassGIS field mappings for the generic GeoJSON parcel adapter."""

from .geojson import ParcelSession


def open_massgis(path, *, vintage):
    """Open a TaxPar GeoJSON export keyed by its statewide LOC_ID."""
    return ParcelSession(
        path,
        dataset="MassGIS Property Tax Parcels",
        vintage=vintage,
        id_field="LOC_ID",
        include_feature=lambda feature: (feature.get("properties") or {}).get("POLY_TYPE") in ("TAX", "FEE"),
    )
