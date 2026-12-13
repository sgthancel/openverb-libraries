import { readFileSync } from "node:fs";
import { createRuntime } from "@openverb/runtime";

const manifest = new URL("../verbs.json", import.meta.url);
const NODE_ID = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/;

export function loadDiagramVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

function checkId(id) {
  if (typeof id !== "string" || !NODE_ID.test(id)) throw new TypeError("Invalid diagram node ID.");
}

function checkLabel(label) {
  if (typeof label !== "string" || label.length > 240 || /[\p{Cc}\p{Cs}]/u.test(label)) {
    throw new TypeError("Expected a single-line diagram label of at most 240 characters.");
  }
}

function validate(nodes, edges) {
  const issues = [];
  const outgoing = new Map([...nodes.keys()].map((id) => [id, []]));
  const adjacent = new Map([...nodes.keys()].map((id) => [id, []]));
  const incoming = new Map([...nodes.keys()].map((id) => [id, 0]));
  if (!nodes.size) issues.push({ severity: "error", code: "empty", message: "The diagram has no nodes." });

  for (const { from, to } of edges.values()) {
    if (!nodes.has(from) || !nodes.has(to)) {
      issues.push({ severity: "error", code: "missing_endpoint", message: `Missing node on edge ${from} -> ${to}.` });
      continue;
    }
    outgoing.get(from).push(to);
    incoming.set(to, incoming.get(to) + 1);
    adjacent.get(from).push(to);
    adjacent.get(to).push(from);
  }

  let components = 0;
  const visited = new Set();
  for (const id of nodes.keys()) {
    if (visited.has(id)) continue;
    components++;
    const stack = [id];
    visited.add(id);
    while (stack.length) {
      for (const neighbor of adjacent.get(stack.pop())) {
        if (visited.has(neighbor)) continue;
        visited.add(neighbor);
        stack.push(neighbor);
      }
    }
  }
  if (components > 1) {
    issues.push({ severity: "warning", code: "disconnected", message: `Found ${components} disconnected components.` });
  }

  const ready = [...nodes.keys()].filter((id) => incoming.get(id) === 0);
  for (let index = 0; index < ready.length; index++) {
    for (const target of outgoing.get(ready[index])) {
      const remaining = incoming.get(target) - 1;
      incoming.set(target, remaining);
      if (remaining === 0) ready.push(target);
    }
  }
  if (ready.length !== nodes.size) {
    issues.push({ severity: "warning", code: "cycle", message: "The diagram contains a directed cycle." });
  }
  return { valid: issues.every(({ severity }) => severity !== "error"), issues };
}

function dotLabel(value) {
  return `"${value.replaceAll("\\", "\\\\").replaceAll('"', '\\"')}"`;
}

export function createDiagramRuntime({ nodes: initialNodes = [], edges: initialEdges = [], policy, onReceipt, onEvent }) {
  if (typeof policy !== "function") throw new TypeError("Expected a host OpenVerb policy function.");
  const nodes = new Map();
  const edges = new Map();

  function addNode({ id, label }) {
    checkId(id);
    checkLabel(label);
    if (!label.trim()) throw new TypeError("A node label cannot be empty.");
    if (nodes.has(id)) throw new Error("A node with this ID already exists.");
    const node = { id, label };
    nodes.set(id, node);
    return { node: { ...node } };
  }

  function addEdge({ from, to, label = "" }) {
    checkId(from);
    checkId(to);
    checkLabel(label);
    const key = `${from}:${to}`;
    if (edges.has(key)) throw new Error("These nodes are already connected in this direction.");
    const edge = { from, to, label };
    edges.set(key, edge);
    return { edge: { ...edge } };
  }

  for (const node of initialNodes) addNode(node);
  for (const edge of initialEdges) addEdge(edge);

  const config = {
    verbs: loadDiagramVerbs(), policy, onReceipt, onEvent,
    handlers: {
      "diagrams/diagram.inspect": async () => ({
        nodes: [...nodes.values()].map((node) => ({ ...node })),
        edges: [...edges.values()].map((edge) => ({ ...edge })),
      }),
      "diagrams/node.add": async (_context, args) => addNode(args),
      "diagrams/edge.connect": async (_context, args) => {
        if (!nodes.has(args.from) || !nodes.has(args.to)) throw new Error("Both edge endpoints must exist.");
        return addEdge(args);
      },
      "diagrams/diagram.validate": async () => validate(nodes, edges),
      "diagrams/diagram.export": async () => {
        if (!validate(nodes, edges).valid) throw new Error("Fix diagram validation errors before export.");
        const names = new Map([...nodes.keys()].map((id, index) => [id, `n${index}`]));
        const lines = ["digraph process {", "  rankdir=LR;", "  node [shape=box];"];
        for (const { id, label } of nodes.values()) {
          lines.push(`  ${names.get(id)} [label=${dotLabel(label)}];`);
        }
        for (const { from, to, label } of edges.values()) {
          const attributes = label ? ` [label=${dotLabel(label)}]` : "";
          lines.push(`  ${names.get(from)} -> ${names.get(to)}${attributes};`);
        }
        lines.push("}", "");
        return { format: "dot", dot: lines.join("\n") };
      },
    },
  };
  return {
    introspect: loadDiagramVerbs,
    // Isolate events and receipt IDs in the npm runtime beta.
    execute: (request) => createRuntime(config).execute(request),
  };
}
