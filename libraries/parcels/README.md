# OpenVerb Parcels

Look up parcels and inspect their neighbors through the Python OpenVerb executor. Use a host-selected RFC 7946 GeoJSON FeatureCollection from any jurisdiction. The dataset needs valid parcel polygons or multipolygons and unique IDs.

| Verb | Behavior |
| --- | --- |
| `parcel.lookup` | Look up geometry by its exact ID within the dataset. |
| `parcel.find_adjoining` | Return shared-edge neighbors, point-only contacts, and overlapping interiors separately. |

```python
from openverb_parcels.geojson import ParcelSession

session = ParcelSession("parcels.geojson", dataset="Municipal parcel export",
                        vintage="2026-10", id_field="parcel_number")
result = session.execute({
    "verb": "parcel.find_adjoining",
    "params": {"parcel_id": "A-14"},
})
```

Omit `id_field` to use GeoJSON feature IDs. Integer IDs are converted to strings. If IDs are only unique within a district, include the district in the identifier before loading the dataset.

The [MassGIS TaxPar preset](https://www.mass.gov/info-details/massgis-data-property-tax-parcels) is available through `openverb_parcels.massgis.open_massgis(path, vintage="...")`. It selects `TAX` and `FEE` features and uses `LOC_ID` as the ID.

Results report the dataset, vintage, and coordinate system (longitude/latitude, `OGC:CRS84`). Split antimeridian-crossing polygons at the antimeridian when exporting. Adjacency uses the exact data supplied, so gaps and overlaps in source mapping affect results. Boundary and legal abutter decisions require separate verification.
