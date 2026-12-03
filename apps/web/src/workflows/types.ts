/** Mirrors apps/api/app/workflows/schema.py (format_version 1) and the /studio workflow routes. */
export type NodeType = "trigger" | "skill" | "ai" | "transform" | "condition" | "http" | "database" | "notify" | "output";
export type Handle = "true" | "false" | "error" | null;

export interface WfNode {
  id: string; type: NodeType; label?: string; config: Record<string, unknown>;
  position?: { x: number; y: number };
}
export interface WfEdge { id: string; source: string; target: string; source_handle?: Handle }
export interface Definition { format_version?: 1; nodes: WfNode[]; edges: WfEdge[] }

export interface WfCheck { id: string; layer: "static" | "security"; status: "pass" | "fail" | "warn"; message: string; node: string | null }
export interface WfReport {
  status: "valid" | "invalid";
  layers: { static: string; security: string; execution: string; approval: string };
  runnable: { test: boolean; run: boolean };
  checks: WfCheck[];
  summary: { passed: number; failed: number; warnings: number };
  note: string;
}
export interface VersionSummary {
  id: string; workflow_id: string; version: number; status: "valid" | "invalid"; source: string; note: string | null;
  approved_at: string | null; created_at: string;
}
export interface Version extends VersionSummary { definition: Definition; report: WfReport; prompt: string | null }
export type ExecStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export interface WorkflowRow {
  id: string; name: string; description: string; created_at: string; updated_at: string; versions: number;
  latest: VersionSummary | null;
  last_execution: { id: string; status: ExecStatus; mode: string; created_at: string } | null;
}
export interface WorkflowDetail extends WorkflowRow { history: VersionSummary[]; version: Version | null }
export interface NodeRun {
  node_id: string; type: NodeType; status: "completed" | "failed" | "skipped"; input: unknown; output: unknown;
  error: string | null; mocked: boolean; detail: Record<string, unknown>; started_at: string; duration_ms: number;
}
export interface Execution {
  id: string; workflow_id: string; workflow_name: string | null; version: number | null; mode: "test" | "run";
  status: ExecStatus; input: unknown; output: unknown; error: string | null; cancel_requested: boolean; retry_of: string | null;
  created_at: string; started_at: string | null; finished_at: string | null; duration_ms: number | null;
  nodes?: NodeRun[]; notifications?: { id: string; recipient: string; message: string }[];
}
export interface CatalogEntry { type: NodeType; label: string; group: string; description: string; status: string }
export interface Catalog {
  nodes: CatalogEntry[]; not_implemented: string[]; http_allowlist: string[];
  limits: { timeout_s: number; node_output_bytes: number; concurrent_runs: number };
}
export interface Draft {
  name: string; description?: string; explanation?: string; definition: Definition; report: WfReport;
  repaired?: boolean; model?: string; saved: false;
  source_format?: string; mapped?: { node: string; type: string; as: string }[]; warnings?: string[];
  unmapped?: { node: string; type: string; reason: string }[];
}
export interface WfStats {
  workflows: number; valid: number; invalid: number; approved: number;
  executions: Partial<Record<ExecStatus, number>>; executions_total: number;
}
export const TERMINAL: ExecStatus[] = ["completed", "failed", "cancelled"];
