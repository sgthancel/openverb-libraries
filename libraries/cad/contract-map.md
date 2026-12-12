# CAD contract map

This inventory compares the existing FreeCAD Workbench manifest with its handlers. The portable column proposes the first DXF scope. Check the selected actions through the published OpenVerb Python executor before treating this inventory as a release contract.

| Workbench verb | Observed input and behavior | Observed success result | Proposed DXF coverage |
| --- | --- | --- | --- |
| `list_objects` | Uses the active document. Returns an error if none is open. | `objects` with internal name, display label, and FreeCAD type ID | List model-space entities with handles, entity types, and layers. |
| `draw_line` | Requires `start` and `end` coordinate arrays. | `objectName` | Create a LINE from two XYZ points. |
| `draw_polyline` | Requires at least two points. Handler accepts optional `closed`, default false, omitted by the manifest. | `objectName` | Create an XY polyline at one elevation. Require three distinct vertices for a closed boundary. |
| `draw_rectangle` | Requires `width` and `height`. Handler accepts optional `x` and `y` defaulting to zero. The rectangle lies on XY at Z=0. | `objectName` | Create a closed XY polyline with positive dimensions. |
| `draw_circle` | Requires `radius`. Handler accepts optional `center`, default origin. | `objectName` | Create an XY circle with a positive radius. |
| `draw_text` | Requires nonempty `text`. Handler accepts optional `position`, default origin. | `objectName` | Create a plain text annotation. Set and document the DXF text height. |
| `move_object` | Requires `objectName` and displacement vector `delta`. Errors on an unknown name. Mutates the object. | Message | Translate supported entities by handle. |
| `rotate_object` | Manifest requires `angle`. Handler reads `angle_deg` and defaults to the origin and positive Z axis. Errors on an unknown name. | Message | Defer until the host bridge can translate the angle field. Start with rotation about Z. |
| `scale_object` | Manifest requires `factor`. Handler reads `scale` and defaults the center to the origin. Errors on an unknown name. | Message | Defer until the host bridge can translate the factor and an actual FreeCAD run verifies the transform. |
| `annotate_dimensions` | Finds the object by internal name, then by label. Requires a valid shape bounding box. Optional offset defaults to 2. The handler appends a unit suffix, defaulting to ft, without converting the measured coordinates. | Annotation names and width, depth, height | Defer until both backends agree on measurement units. Start with plain text annotations. |
| `export_dxf` | Requires `path`. Handler accepts optional `objectNames`, otherwise uses all active-document objects. Unknown selection names are filtered out. | Message | Export the complete drawing to a host-selected new file. Define subset export separately when needed. |

## Compatibility rules

- Keep FreeCAD internal names and DXF handles opaque and scoped to their document. Expose display labels and DXF layers separately.
- Use finite coordinates. State drawing units in the session and fixture metadata. Preserve DXF unit settings on export. When a drawing declares no units, require a known unit before comparing absolute measurements across backends.
- Preserve existing FreeCAD names and parameters at its entry point. Translate arguments in its adapter when the shared contract differs. Normalize backend errors to the published OpenVerb action result at the adapter boundary.
- Verify export by reopening the file and inspecting geometry and labels. The demo keeps the input drawing intact.

## First shared fixture

Create a 100 × 60 boundary on the XY plane, add one line and a text label, then export a new DXF. Reopen it and compare boundary extents and closure, line endpoints, and annotation content. Accept equivalent DXF entity representations when the geometry matches.

FreeCAD 1.0.2 created the boundary, line, plain text, and two dimension labels in memory. The DXF from the default exporter reopened in ezdxf with millimetre units and five lines, including the four closed boundary edges. It contained no text entities. The local DXF backend preserved the same geometry and the three labels when they were added as DXF text. Label export through the existing FreeCAD handler needs a separate fix or an explicit backend capability limit.
