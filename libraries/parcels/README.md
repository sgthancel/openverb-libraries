# OpenVerb Parcels

Read a local [MassGIS Property Tax Parcels](https://www.mass.gov/info-details/massgis-data-property-tax-parcels) export through the published Python OpenVerb executor. Export the TaxPar layer as RFC 7946 GeoJSON in longitude/latitude and retain the `POLY_TYPE`, `TOWN_ID`, `MAP_PAR_ID`, and `LOC_ID` fields. Load all municipalities that may contain neighbors of interest. The adapter indexes `TAX` and `FEE` features with populated IDs. Filter out incomplete records before export.

| Verb | Behavior |
| --- | --- |
| `parcel.lookup` | Return a polygon or multipolygon by numeric town ID and exact map parcel ID. Missing and ambiguous matches return errors. |
| `parcel.find_adjoining` | Return separate lists for shared edges, point-only contact, and overlapping interiors. |

```python
from openverb_parcels.massgis import ParcelSession

session = ParcelSession("taxpar.geojson", vintage="2026-10 download")
result = session.execute({
    "verb": "parcel.lookup",
    "params": {"town_id": 1, "map_par_id": "your-map-parcel-id"},
})
```

Each result identifies the dataset, host-supplied vintage, and coordinate system. Spatial comparisons use the exact exported geometry. Gaps and overlaps in source mapping can affect the result, and adjacency is limited to the polygons supplied. Use the results to review assessor mapping. Legal abutter determinations and surveyed boundaries require separate verification.
