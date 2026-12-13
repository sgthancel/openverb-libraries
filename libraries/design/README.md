# OpenVerb Design

`@openverb/design` provides an SVG-backed adapter for design variants. The host supplies trusted SVG artboards, optional raster assets, and an OpenVerb policy callback to `createDesignRuntime`.

| Verb | What it does |
| --- | --- |
| `canvas.list_artboards` | Lists artboards and the IDs and types of their editable layers. |
| `layer.inspect` | Shows supported properties and their current values. |
| `component.set_property` | Changes literal text, a hex fill or stroke, or a host-provided image asset. |
| `artboard.export` | Returns the edited SVG as text for the host to save or render. |

Each artboard has `id`, `title`, and `svg` fields. SVG elements need unique IDs to be addressed. Text edits apply to leaf text and tspan elements; use a child span's ID to preserve other spans and their layout. Fill and stroke edits set SVG presentation attributes, which CSS in the template can override. Image edits select an ID from the host's `assets` object, whose entries contain `mimeType` and `bytes` for a PNG or JPEG. The adapter edits trusted SVGs and preserves template content outside the requested edit. The host is responsible for deciding which SVG templates are suitable to render.

Pack the library with `npm pack`, install the tarball into an empty project, and run its example:

```sh
node node_modules/@openverb/design/examples/demo.js
```
