# OpenVerb Dashboards

`@openverb/dashboards` provides an in-memory reference adapter for dashboard views backed by host-supplied records. The app supplies the data and renders charts from the adapter's results.

| Verb | What it does |
| --- | --- |
| `dashboard.list_views` | Lists views and their chart IDs. |
| `filter.set` | Changes the selected values for one allowed field. An empty array clears that field. |
| `chart.inspect` | Returns grouped chart rows and the number of source rows that matched the filters. |
| `view.export` | Returns CSV for the same filtered chart data. |

Create a runtime with host-defined `views` and an OpenVerb `policy` callback:

```js
import { createDashboardRuntime } from "@openverb/dashboards";

const runtime = createDashboardRuntime({
  views: [{
    id: "sales",
    title: "Sales",
    rows: [{ region: "North", product: "Bridges", revenue: 120 }],
    filterFields: ["region"],
    charts: [{
      id: "revenue", title: "Revenue by product",
      groupBy: "product", aggregate: "sum", valueField: "revenue",
    }],
  }],
  policy,
});
const result = await runtime.execute({
  verbId: "chart.inspect",
  args: { view_id: "sales", chart_id: "revenue" },
  actor: { type: "user", id: "reviewer" },
  context: {},
});
```

Each chart groups records by a text field and either counts records or sums a finite numeric field. Multiple selected values within a field use OR, and filters on different fields use AND. Create a runtime per viewer when their filters need to be independent. CSV exports quote text fields and prefix formula-like text with an apostrophe. The JSON chart data keeps the unmodified labels.

Pack the library with `npm pack`, install the tarball into an empty project, and run its example:

```sh
node node_modules/@openverb/dashboards/examples/demo.js
```
