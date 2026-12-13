# OpenVerb Diagrams

`@openverb/diagrams` edits directed process diagrams through the npm OpenVerb framework runtime. Create a session with `createDiagramRuntime({ nodes, edges, policy })`. Initial nodes and edges are optional. The host supplies the policy callback.

| Verb | What it does |
| --- | --- |
| `diagram.inspect` | Lists nodes and directed connections. |
| `node.add` | Adds a uniquely identified node with a text label. |
| `edge.connect` | Connects two existing nodes with an optional label. |
| `diagram.validate` | Reports missing endpoints, disconnected components, and cycles. |
| `diagram.export` | Returns Graphviz DOT text for the host to save or render. |

Nodes use `{ id, label }` and edges use `{ from, to, label }`. An empty graph or an edge with a missing endpoint prevents export. Disconnected components and directed cycles are warnings because they can be intentional. Edits and exports stay in the session.

Pack the library with `npm pack`, install the tarball and `@viz-js/viz` into an empty project, and run the example. Viz.js is used for the example's Graphviz checks. Production installs need only the OpenVerb runtime.

```sh
node node_modules/@openverb/diagrams/examples/demo.js
```
