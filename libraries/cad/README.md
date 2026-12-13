# OpenVerb CAD

The local DXF pilot lists model-space objects and adds lines, planar polylines, and text through the published Python OpenVerb executor. The host selects the source and destination when creating a `DrawingSession`. Edits stay in memory until export. Export fails if the destination already exists. Coordinates and text height use drawing units.

See the [verb manifest](https://github.com/sgthancel/openverb-libraries/blob/main/libraries/cad/src/openverb_cad/verbs.json) and the [FreeCAD contract map](https://github.com/sgthancel/openverb-libraries/blob/main/libraries/cad/contract-map.md). Run the sample from the workspace root:

```sh
python -m pip install ./libraries/cad
python libraries/cad/examples/demo.py
```
