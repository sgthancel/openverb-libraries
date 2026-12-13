# OpenVerb 3D

`@openverb/3d` opens a self-contained, core glTF 2.0 binary scene (GLB) using glTF Transform and executes actions through the OpenVerb runtime. The pilot supports static scenes without glTF extensions.

| Verb | Behavior |
| --- | --- |
| `scene.list_objects` | List nodes, local transforms, mesh primitives, and available materials. |
| `object.set_transform` | Set a node's local translation, unit quaternion rotation, and scale. |
| `material.assign` | Assign an existing material to a mesh primitive on one node. Shared meshes are separated when necessary. |
| `scene.export` | Write a new GLB and return the changed node indices with the OpenVerb receipt. |

Object, material, and primitive indices are zero-based. Create the runtime with `await createSceneRuntime({ source: "model.glb", destination: "edited.glb", policy })` and call `execute` with a standard OpenVerb request. The destination directory must exist and support hard links. The source and any existing destination are preserved.
