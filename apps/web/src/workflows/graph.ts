/** Pure helpers for the editor: node creation, connection rules (mirroring the server's validator, which stays the
 * authority) and conversion between the stored definition and React Flow's node/edge objects. */
import type { Definition, Handle, NodeType, WfEdge, WfNode } from "./types";

export const DEFAULT_CONFIG: Record<NodeType, () => Record<string, unknown>> = {
  trigger: () => ({ kind: "manual" }),
  skill: () => ({ skill: "", input: {} }),
  ai: () => ({ prompt: "Summarize: {{input}}" }),
  transform: () => ({ output: {} }),
  condition: () => ({ left: "{{input.total}}", op: "gt", right: 100 }),
  http: () => ({ method: "GET", url: "https://api.example.com/", mock_response: { status: 200, body: {} } }),
  database: () => ({ operation: "put", collection: "records", key: "{{input.id}}", value: "{{input}}" }),
  notify: () => ({ channel: "in_app", recipient: "team", message: "Workflow finished" }),
  output: () => ({ output: {} }),
};

export const NODE_ID_RE = /^[a-z][a-z0-9_]{0,39}$/;

export function uniqueId(base: string, taken: Iterable<string>): string {
  const used = new Set(taken);
  const clean = base.toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 30) || "node";
  const start = /^[a-z]/.test(clean) ? clean : `n_${clean}`;
  let id = start;
  for (let n = 2; used.has(id); n++) id = `${start}_${n}`;
  return id;
}

export function newNode(type: NodeType, d: Definition, position = { x: 80, y: 80 }): WfNode {
  return { id: uniqueId(type === "trigger" ? "start" : type, d.nodes.map((n) => n.id)), type, label: "", config: DEFAULT_CONFIG[type](), position };
}

/** Source handles a node offers. "out" is the normal connection (source_handle null). */
export function sourceHandles(type: NodeType): ("out" | "true" | "false" | "error")[] {
  if (type === "output") return [];
  if (type === "condition") return ["true", "false", "error"];
  if (type === "trigger") return ["out"];
  return ["out", "error"];
}
export const toHandle = (h: string | null | undefined): Handle => (h === "true" || h === "false" || h === "error" ? h : null);

function reaches(d: Definition, from: string, to: string): boolean {
  const seen = new Set<string>();
  const stack = [from];
  while (stack.length) {
    const cur = stack.pop()!;
    if (cur === to) return true;
    if (seen.has(cur)) continue;
    seen.add(cur);
    for (const e of d.edges) if (e.source === cur) stack.push(e.target);
  }
  return false;
}

/** Why a connection is refused, or null when it is allowed. */
export function connectionProblem(d: Definition, source: string, target: string, handle: Handle): string | null {
  const s = d.nodes.find((n) => n.id === source), t = d.nodes.find((n) => n.id === target);
  if (!s || !t) return "unknown node";
  if (source === target) return "a node cannot connect to itself";
  if (t.type === "trigger") return "the trigger cannot have incoming connections";
  if (s.type === "output") return "an output ends a path";
  if (s.type === "condition" && handle === null) return "use the condition's 'true' or 'false' output";
  if (s.type !== "condition" && (handle === "true" || handle === "false")) return "only conditions have true/false outputs";
  if (handle === "error" && d.edges.some((e) => e.source === source && e.source_handle === "error")) return "this node already has an error connection";
  if (d.edges.some((e) => e.source === source && e.target === target && (e.source_handle ?? null) === handle)) return "already connected";
  if (reaches(d, target, source)) return "this connection would create a loop (loops are not supported)";
  return null;
}

export function connect(d: Definition, source: string, target: string, handle: Handle): Definition {
  const ids = new Set(d.edges.map((e) => e.id));
  let n = d.edges.length + 1;
  while (ids.has(`e${n}`)) n++;
  const edge: WfEdge = { id: `e${n}`, source, target, source_handle: handle };
  return { ...d, edges: [...d.edges, edge] };
}

export function removeNode(d: Definition, id: string): Definition {
  return { ...d, nodes: d.nodes.filter((n) => n.id !== id), edges: d.edges.filter((e) => e.source !== id && e.target !== id) };
}

/** Rename a node and every reference to it ({{nodes.<old>.…}}) and connection. */
export function renameNode(d: Definition, from: string, to: string): Definition {
  const re = new RegExp(`\\{\\{\\s*nodes\\.${from}(?=[.\\s}])`, "g");
  const swap = (v: unknown): unknown =>
    typeof v === "string" ? v.replace(re, `{{nodes.${to}`)
      : Array.isArray(v) ? v.map(swap)
        : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, swap(x)])) : v;
  return {
    ...d,
    nodes: d.nodes.map((n) => ({ ...n, id: n.id === from ? to : n.id, config: swap(n.config) as Record<string, unknown> })),
    edges: d.edges.map((e) => ({ ...e, source: e.source === from ? to : e.source, target: e.target === from ? to : e.target })),
  };
}

export const emptyDefinition = (): Definition => ({ format_version: 1, nodes: [{ id: "start", type: "trigger", label: "Start", config: { kind: "manual" }, position: { x: 60, y: 120 } }], edges: [] });

/** Deep equality for expected-vs-actual comparison in test runs (JSON values only). */
export function sameJson(a: unknown, b: unknown): boolean {
  return JSON.stringify(sortKeys(a)) === JSON.stringify(sortKeys(b));
}
function sortKeys(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(sortKeys);
  if (v && typeof v === "object") return Object.fromEntries(Object.keys(v as object).sort().map((k) => [k, sortKeys((v as Record<string, unknown>)[k])]));
  return v;
}
