/** HTTP client for the local AI Agent Builder API. No `vscode` import: unit-testable with plain Node.
 * The Studio API only answers loopback clients, so the extension only talks to a local backend. */

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export interface SkillRow {
  id: string; slug: string; name: string; description: string; versions: number;
  latest: { id: string; skill_id: string; slug: string; version: string; kind: string; status: string; file_count: number } | null;
}
export interface VersionDetail {
  id: string; slug: string; version: string; kind: string; status: string;
  files: { path: string; size: number }[];
  manifest: { name: string; description: string; input_schema: unknown; output_schema: unknown; origin?: string };
  validation: { status: string; report: { failure_category?: string; summary?: Record<string, number> } } | null;
}
export interface Job { id: string; status: string; stage: string | null; error: string | null; skill_version_id: string | null; provider: string | null }
export interface InstallPlan {
  analysis: { root: string; languages: string[]; frameworks: string[]; git: { branch: string; dirty: boolean } | null };
  target: string; dest: string; files: { path: string; bytes: number }[]; conflicts: string[]; blockers: string[];
  branch: string | null; token: string;
}
export interface InstallResult { created: string[]; branch: string | null; original_branch: string | null; rollback: { bash: string; powershell: string } }
export interface WorkflowRow { id: string; name: string; description: string; versions: number; latest: { version: number; status: string; approved_at: string | null } | null }
export interface NodeRun { node_id: string; type: string; status: string; output: unknown; error: string | null; mocked: boolean; duration_ms: number; detail: Record<string, unknown> }
export interface Execution {
  id: string; workflow_name: string | null; version: number | null; mode: string; status: string; output: unknown;
  error: string | null; duration_ms: number | null; nodes?: NodeRun[];
}
export interface ProjectAnalysis { root: string; languages: string[]; frameworks: string[]; git: { branch: string; head: string; dirty: boolean } | null }

const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]", "::1"]);

/** The Studio API is local-only; refuse to send workspace paths or code to any other host. */
export function checkApiUrl(raw: string): URL {
  let url: URL;
  try { url = new URL(raw); } catch { throw new ApiError(`aiAgentBuilder.apiUrl is not a URL: ${raw}`, 0); }
  if (url.protocol !== "http:" && url.protocol !== "https:") throw new ApiError(`aiAgentBuilder.apiUrl must be http(s): ${raw}`, 0);
  if (!LOOPBACK.has(url.hostname)) throw new ApiError(`aiAgentBuilder.apiUrl must point to this machine (localhost/127.0.0.1), got ${url.hostname}`, 0);
  return url;
}

export class Client {
  private readonly base: string;
  constructor(apiUrl: string, private readonly timeoutMs = 30_000, private readonly fetchImpl: typeof fetch = fetch) {
    this.base = checkApiUrl(apiUrl).toString().replace(/\/+$/, "");
  }

  async request<T>(method: string, path: string, body?: unknown, raw = false): Promise<T> {
    let r: Response;
    try {
      r = await this.fetchImpl(this.base + path, {
        method, headers: body === undefined ? undefined : { "content-type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(this.timeoutMs),
      });
    } catch (e) {
      const why = (e as Error).name === "TimeoutError" ? `timed out after ${this.timeoutMs / 1000}s` : (e as Error).message;
      throw new ApiError(`AI Agent Builder API not reachable at ${this.base} (${why}). Start it with: cd apps/api && python -m uvicorn app.main:app`, 0);
    }
    const text = await r.text();
    let data: unknown = text;
    if (!raw || !r.ok) { try { data = text ? JSON.parse(text) : undefined; } catch { /* plain text */ } }
    if (!r.ok) throw new ApiError(detail(data) ?? `HTTP ${r.status}`, r.status);
    return data as T;
  }

  health() { return this.request<{ status: string }>("GET", "/health"); }
  ready() { return this.request<{ status: string; checks: Record<string, boolean> }>("GET", "/health/ready"); }
  skills() { return this.request<SkillRow[]>("GET", "/studio/skills"); }
  version(id: string) { return this.request<VersionDetail>("GET", `/studio/versions/${encodeURIComponent(id)}`); }
  file(id: string, path: string) {
    return this.request<string>("GET", `/studio/versions/${encodeURIComponent(id)}/files/${path.split("/").map(encodeURIComponent).join("/")}`, undefined, true);  // file text as-is, even manifest.json
  }
  validate(id: string) {
    return this.request<{ status: string; report: { failure_category?: string; summary?: Record<string, number> } }>("POST", `/studio/versions/${encodeURIComponent(id)}/validate`);
  }
  generate(prompt: string, kind: "auto" | "instructions" | "code" = "auto") { return this.request<Job>("POST", "/studio/skills/generate", { prompt, kind }); }
  job(id: string) { return this.request<Job>("GET", `/studio/jobs/${encodeURIComponent(id)}`); }
  analyze(path: string) { return this.request<ProjectAnalysis>("POST", "/studio/projects/analyze", { path }); }
  installPlan(versionId: string, path: string, target: string) {
    return this.request<InstallPlan>("POST", `/studio/versions/${encodeURIComponent(versionId)}/project/plan`, { path, target });
  }
  installApply(versionId: string, path: string, target: string, token: string) {
    return this.request<InstallResult>("POST", `/studio/versions/${encodeURIComponent(versionId)}/project/apply`, { path, target, token });
  }
  workflows() { return this.request<WorkflowRow[]>("GET", "/studio/workflows"); }
  runWorkflow(id: string, input: unknown, mode: "test" | "run" = "test") {
    return this.request<Execution>("POST", `/studio/workflows/${encodeURIComponent(id)}/executions`, { input, mode });
  }
  execution(id: string) { return this.request<Execution>("GET", `/studio/executions/${encodeURIComponent(id)}`); }

  /** Poll until `done(value)`; resolves with the last value. Gives up after `limitMs` (the server keeps working). */
  async waitFor<T>(get: () => Promise<T>, done: (v: T) => boolean, opts: { intervalMs?: number; limitMs?: number; onTick?: (v: T) => void; cancelled?: () => boolean } = {}): Promise<T> {
    const { intervalMs = 1000, limitMs = 30 * 60_000, onTick, cancelled } = opts;
    const t0 = Date.now();
    for (;;) {
      const v = await get();
      onTick?.(v);
      if (done(v)) return v;
      if (cancelled?.()) throw new ApiError("stopped waiting (the job keeps running on the server)", 0);
      if (Date.now() - t0 > limitMs) throw new ApiError(`still not finished after ${Math.round(limitMs / 1000)}s; check the Studio`, 0);
      await new Promise((r) => setTimeout(r, intervalMs));
    }
  }
}

function detail(data: unknown): string | undefined {
  if (data && typeof data === "object" && "detail" in data) {
    const d = (data as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (d && typeof d === "object" && "message" in d) return String((d as { message: unknown }).message);
    return JSON.stringify(d);
  }
  return typeof data === "string" && data ? data.slice(0, 300) : undefined;
}

/** Plain-text rendering of an execution, for the output channel. Everything comes from the stored execution. */
export function formatExecution(ex: Execution): string {
  const lines = [`${ex.workflow_name ?? "workflow"} v${ex.version} · ${ex.mode} · ${ex.status}${ex.duration_ms != null ? ` · ${ex.duration_ms} ms` : ""}`];
  for (const n of ex.nodes ?? []) {
    const extra = [n.mocked ? "MOCKED" : "", typeof n.detail?.skill === "string" ? n.detail.skill : "", typeof n.detail?.model === "string" ? `model ${n.detail.model}` : ""].filter(Boolean).join(", ");
    lines.push(`  ${n.status.padEnd(9)} ${n.node_id} (${n.type})${extra ? ` [${extra}]` : ""}${n.status === "skipped" ? "" : ` ${n.duration_ms} ms`}`);
    if (n.error) lines.push(`            error: ${n.error}`);
  }
  if (ex.error) lines.push(`error: ${ex.error}`);
  if (ex.status === "completed") lines.push(`output: ${JSON.stringify(ex.output, null, 2)}`);
  return lines.join("\n");
}

/** What the approval dialog shows before anything is written into the workspace. */
export function formatPlan(p: InstallPlan): string {
  const lines = [`Creates ${p.files.length} file(s) under ${p.dest}${p.branch ? ` on a new git branch ${p.branch}` : ""}. Nothing existing is modified.`];
  for (const f of p.files.slice(0, 12)) lines.push(`  + ${f.path} (${f.bytes} B)`);
  if (p.files.length > 12) lines.push(`  … ${p.files.length - 12} more`);
  for (const b of p.blockers) lines.push(`BLOCKED: ${b}`);
  return lines.join("\n");
}
