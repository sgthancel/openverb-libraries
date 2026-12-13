import { readFileSync } from "node:fs";
import { createRuntime } from "@openverb/runtime";

const manifest = new URL("../verbs.json", import.meta.url);

export function loadDashboardVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

function nonempty(value) {
  return typeof value === "string" && value.trim().length > 0 && value.length <= 160;
}

function scalar(value) {
  return value === null || typeof value === "boolean" || typeof value === "string" || Number.isFinite(value);
}

function viewIndex(definitions) {
  if (!Array.isArray(definitions)) throw new TypeError("Expected an array of dashboard views.");
  const views = new Map();
  for (const { id, title, rows, filterFields = [], charts } of definitions) {
    if (!nonempty(id) || typeof title !== "string" || views.has(id)) {
      throw new TypeError("Each view needs a unique ID and a title.");
    }
    if (!Array.isArray(rows) || !rows.every((row) => (
      row && [Object.prototype, null].includes(Object.getPrototypeOf(row)) && Object.values(row).every(scalar)
    ))) {
      throw new TypeError("View rows must be objects with JSON scalar values.");
    }
    if (!Array.isArray(filterFields) || !filterFields.every(nonempty) || !Array.isArray(charts)) {
      throw new TypeError("Expected filter fields and chart definitions.");
    }
    const chartIndex = new Map();
    for (const chart of charts) {
      if (!nonempty(chart.id) || typeof chart.title !== "string" || !nonempty(chart.groupBy) ||
          chartIndex.has(chart.id) || !["count", "sum"].includes(chart.aggregate) ||
          (chart.aggregate === "sum" && !nonempty(chart.valueField))) {
        throw new TypeError("Each chart needs a unique ID, title, group field, and valid aggregation.");
      }
      for (const row of rows) {
        if (!Object.hasOwn(row, chart.groupBy) || typeof row[chart.groupBy] !== "string" ||
            (chart.aggregate === "sum" && (!Object.hasOwn(row, chart.valueField) || !Number.isFinite(row[chart.valueField])))) {
          throw new TypeError("A chart needs a text group and finite numeric values for sums.");
        }
      }
      chartIndex.set(chart.id, { ...chart });
    }
    views.set(id, {
      title, rows: rows.map((row) => ({ ...row })), allowedFields: new Set(filterFields),
      chartIndex, filters: new Map(),
    });
  }
  return views;
}

function chartData(views, viewId, chartId) {
  const view = views.get(viewId);
  const chart = view?.chartIndex.get(chartId);
  if (!chart) throw new Error("Unknown dashboard view or chart.");
  const totals = new Map();
  let matched = 0;
  const filters = [...view.filters];
  for (const row of view.rows) {
    if (!filters.every(([field, values]) => Object.hasOwn(row, field) && values.has(row[field]))) continue;
    const label = row[chart.groupBy];
    const value = chart.aggregate === "count" ? 1 : row[chart.valueField];
    const sum = (totals.get(label) ?? 0) + value;
    if (!Number.isFinite(sum)) throw new Error("Chart aggregation exceeded the numeric range.");
    totals.set(label, sum);
    matched++;
  }
  return {
    view_id: viewId, chart_id: chartId,
    columns: [chart.groupBy, chart.aggregate === "count" ? "count" : chart.valueField],
    rows: [...totals], matched_rows: matched,
  };
}

function csvCell(value) {
  if (typeof value === "number") return String(value);
  // Prefix formula-like labels with visible text and quote the entire field.
  const text = /^(?:[\t\r\n]|\s*[=+\-@＝＋－＠])/u.test(value) ? `'${value}` : value;
  return `"${text.replaceAll('"', '""')}"`;
}

/**
 * Create a dashboard session with host-selected data and an OpenVerb policy.
 * Use one session per viewer when filters must be independent.
 */
export function createDashboardRuntime({ views: definitions, policy, onReceipt, onEvent }) {
  if (typeof policy !== "function") throw new TypeError("Expected a host OpenVerb policy function.");
  const views = viewIndex(definitions);
  const config = {
    verbs: loadDashboardVerbs(), policy, onReceipt, onEvent,
    handlers: {
      "dashboards/dashboard.list_views": async () => ({
        views: [...views].map(([id, view]) => ({
          view_id: id, title: view.title,
          charts: [...view.chartIndex].map(([chartId, chart]) => ({ chart_id: chartId, title: chart.title })),
        })),
      }),
      "dashboards/filter.set": async (_context, { view_id, field, values }) => {
        const view = views.get(view_id);
        if (!view?.allowedFields.has(field)) throw new Error("Unknown view or unsupported filter field.");
        if (values.length) view.filters.set(field, new Set(values));
        else view.filters.delete(field);
        return { view_id, filters: [...view.filters].map(([key, selected]) => ({
          field: key, values: [...selected],
        })) };
      },
      "dashboards/chart.inspect": async (_context, { view_id, chart_id }) => chartData(views, view_id, chart_id),
      "dashboards/view.export": async (_context, { view_id, chart_id }) => {
        const { columns, rows } = chartData(views, view_id, chart_id);
        const csv = [columns, ...rows].map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
        return { content_type: "text/csv", csv, row_count: rows.length };
      },
    },
  };
  return {
    introspect: loadDashboardVerbs,
    // Isolate events and receipt IDs in the npm runtime beta.
    execute: (request) => createRuntime(config).execute(request),
  };
}
