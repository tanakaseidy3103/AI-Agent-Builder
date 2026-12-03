/** AI Agent Builder for VS Code and Cursor: a thin client of the local AI Agent Builder API.
 * Nothing is generated, validated or executed here: the backend does it (Docker sandbox, validators, workflow runtime).
 * Files are written into the workspace only by the backend's install endpoint, after the user approves the exact plan. */
import * as vscode from "vscode";
import { ApiError, Client, formatExecution, formatPlan, type Execution, type SkillRow, type WorkflowRow } from "./client";

const SCHEME = "aab";
const TARGETS = [
  { label: "Claude Code", target: "claude-code", detail: ".claude/skills/<skill>" },
  { label: "Codex", target: "codex", detail: ".agents/skills/<skill>" },
  { label: "Cursor", target: "cursor", detail: ".cursor/skills/<skill>" },
];

function client(): Client {
  const cfg = vscode.workspace.getConfiguration("aiAgentBuilder");
  return new Client(cfg.get<string>("apiUrl", "http://127.0.0.1:8000"));
}
const studioUrl = () => vscode.workspace.getConfiguration("aiAgentBuilder").get<string>("studioUrl", "http://localhost:5173");

async function report<T>(work: () => Promise<T>): Promise<T | undefined> {
  try {
    return await work();
  } catch (e) {
    const msg = e instanceof ApiError || e instanceof Error ? e.message : String(e);
    void vscode.window.showErrorMessage(`AI Agent Builder: ${msg}`);
    return undefined;
  }
}

// ------------------------------------------------------------------ tree views

type SkillItem = vscode.TreeItem & { skill?: SkillRow };
type WorkflowItem = vscode.TreeItem & { workflow?: WorkflowRow };

export class SkillsProvider implements vscode.TreeDataProvider<SkillItem> {
  private changed = new vscode.EventEmitter<void>();
  readonly onDidChangeTreeData = this.changed.event;
  lastError: string | null = null;
  refresh() { this.changed.fire(); }
  getTreeItem(i: SkillItem) { return i; }
  async getChildren(): Promise<SkillItem[]> {
    try {
      const rows = await client().skills();
      this.lastError = null;
      return rows.filter((s) => s.latest).map((s) => {
        const item: SkillItem = new vscode.TreeItem(s.slug, vscode.TreeItemCollapsibleState.None);
        item.description = `${s.latest!.version} · ${s.latest!.status}`;
        item.tooltip = `${s.name}\n${s.description}\n${s.latest!.kind} Skill, ${s.versions} version(s)`;
        item.contextValue = s.latest!.status === "validation_failed" ? "skillFailed" : "skill";
        item.iconPath = new vscode.ThemeIcon(s.latest!.status === "verified" ? "pass" : s.latest!.status === "validated" ? "circle-outline" : "error");
        item.command = { command: "aiAgentBuilder.openSkill", title: "Open", arguments: [item] };
        item.skill = s;
        return item;
      });
    } catch (e) {
      this.lastError = (e as Error).message;
      const item = new vscode.TreeItem("API not reachable — click to retry");
      item.tooltip = this.lastError;
      item.iconPath = new vscode.ThemeIcon("warning");
      item.command = { command: "aiAgentBuilder.refresh", title: "Retry" };
      return [item];
    }
  }
}

export class WorkflowsProvider implements vscode.TreeDataProvider<WorkflowItem> {
  private changed = new vscode.EventEmitter<void>();
  readonly onDidChangeTreeData = this.changed.event;
  refresh() { this.changed.fire(); }
  getTreeItem(i: WorkflowItem) { return i; }
  async getChildren(): Promise<WorkflowItem[]> {
    try {
      return (await client().workflows()).map((w) => {
        const item: WorkflowItem = new vscode.TreeItem(w.name, vscode.TreeItemCollapsibleState.None);
        item.description = w.latest ? `v${w.latest.version} · ${w.latest.status}${w.latest.approved_at ? " · approved" : ""}` : "";
        item.tooltip = w.description || w.name;
        item.contextValue = "workflow";
        item.iconPath = new vscode.ThemeIcon(w.latest?.status === "valid" ? "symbol-event" : "error");
        item.workflow = w;
        return item;
      });
    } catch {
      return [Object.assign(new vscode.TreeItem("API not reachable"), { iconPath: new vscode.ThemeIcon("warning") })];
    }
  }
}

// ------------------------------------------------------------------ commands

async function pickSkill(given?: SkillItem, filter?: (s: SkillRow) => boolean): Promise<SkillRow | undefined> {
  if (given?.skill) return given.skill;
  const rows = (await client().skills()).filter((s) => s.latest && (!filter || filter(s)));
  if (!rows.length) { void vscode.window.showInformationMessage("AI Agent Builder: no Skills yet. Generate one first."); return undefined; }
  const pick = await vscode.window.showQuickPick(rows.map((s) => ({ label: s.slug, description: `${s.latest!.version} · ${s.latest!.status}`, detail: s.description, s })),
    { placeHolder: "Choose a Skill" });
  return pick?.s;
}

function workspaceRoot(): string | undefined {
  const folders = vscode.workspace.workspaceFolders;
  if (!folders?.length) { void vscode.window.showWarningMessage("AI Agent Builder: open a folder first."); return undefined; }
  return folders[0].uri.fsPath;
}

export async function generateSkill(output: vscode.OutputChannel, preset?: string): Promise<string | undefined> {
  const selection = vscode.window.activeTextEditor?.document.getText(vscode.window.activeTextEditor.selection).trim();
  const prompt = preset ?? await vscode.window.showInputBox({
    title: "Generate a Skill", prompt: "Describe the task in plain language (at least 10 characters)",
    value: selection ? `Create a Skill that: ${selection.slice(0, 500)}` : "", validateInput: (v) => (v.trim().length < 10 ? "Write at least 10 characters." : undefined),
  });
  if (!prompt) return undefined;
  const c = client();
  return vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "AI Agent Builder", cancellable: true }, async (progress, token) => {
    const job = await c.generate(prompt.trim());
    output.appendLine(`[generate] job ${job.id} started`);
    const done = await c.waitFor(() => c.job(job.id), (j) => j.status === "completed" || j.status === "failed", {
      intervalMs: 1500, cancelled: () => token.isCancellationRequested,
      onTick: (j) => progress.report({ message: `${j.status}${j.stage ? `: ${j.stage}` : ""}` }),
    });
    if (done.status === "failed") throw new ApiError(`generation failed: ${done.error}`, 0);
    const v = await c.version(done.skill_version_id!);
    output.appendLine(`[generate] ${v.slug}@${v.version} is ${v.status} (model ${done.provider})`);
    const next = await vscode.window.showInformationMessage(`${v.slug}@${v.version} is ${v.status}.`, "Open SKILL.md", "Install into workspace");
    if (next === "Open SKILL.md") await openFile(v.id, "SKILL.md");
    if (next === "Install into workspace") await installSkill(output, undefined, v.id);
    return v.id;
  });
}

async function openFile(versionId: string, path: string) {
  const doc = await vscode.workspace.openTextDocument(vscode.Uri.from({ scheme: SCHEME, path: `/${versionId}/${path}` }));
  await vscode.window.showTextDocument(doc, { preview: true });
}

export async function installSkill(output: vscode.OutputChannel, item?: SkillItem, versionId?: string) {
  const root = workspaceRoot();
  if (!root) return undefined;
  let vid = versionId;
  if (!vid) {
    const s = await pickSkill(item, (x) => x.latest!.status !== "validation_failed");
    if (!s) return undefined;
    vid = s.latest!.id;
  }
  const target = (await vscode.window.showQuickPick(TARGETS.map((t) => ({ ...t, description: t.detail })), { placeHolder: "Which tool should load it?" }))?.target;
  if (!target) return undefined;
  const c = client();
  const plan = await c.installPlan(vid, root, target);
  output.appendLine(`[install] plan for ${root}:\n${formatPlan(plan)}`);
  if (plan.blockers.length) { void vscode.window.showWarningMessage(`Cannot install: ${plan.blockers.join("; ")}`); return plan; }
  const approve = `Approve and create ${plan.files.length} files`;
  // the ONLY way to write files: the user approves the exact plan in a modal dialog (no bypass parameter on purpose)
  const answer = await vscode.window.showWarningMessage(`Install into this workspace?`, { modal: true, detail: formatPlan(plan) }, approve);
  if (answer !== approve) { output.appendLine("[install] not approved: nothing was written"); return plan; }
  const result = await c.installApply(vid, root, target, plan.token);
  output.appendLine(`[install] created ${result.created.length} file(s)${result.branch ? ` on branch ${result.branch}` : ""}\n  undo: ${process.platform === "win32" ? result.rollback.powershell : result.rollback.bash}`);
  void vscode.window.showInformationMessage(`Installed ${result.created.length} files${result.branch ? ` on branch ${result.branch}` : ""}. The undo command is in the AI Agent Builder output.`);
  return result;
}

export async function runWorkflowTest(output: vscode.OutputChannel, item?: WorkflowItem, preset?: { id: string; input: unknown }): Promise<Execution | undefined> {
  const c = client();
  let id = preset?.id ?? item?.workflow?.id;
  if (!id) {
    const rows = await c.workflows();
    const pick = await vscode.window.showQuickPick(rows.map((w) => ({ label: w.name, description: w.latest ? `v${w.latest.version} · ${w.latest.status}` : "", id: w.id })), { placeHolder: "Choose a workflow to test" });
    id = pick?.id;
  }
  if (!id) return undefined;
  let input = preset?.input;
  if (input === undefined) {
    const text = await vscode.window.showInputBox({ title: "Test input (JSON object)", value: "{}", validateInput: (v) => {
      try { const x = JSON.parse(v); return x && typeof x === "object" && !Array.isArray(x) ? undefined : "Must be a JSON object"; } catch (e) { return (e as Error).message; }
    } });
    if (text === undefined) return undefined;
    input = JSON.parse(text);
  }
  const started = await c.runWorkflow(id, input, "test");
  const ex = await c.waitFor(() => c.execution(started.id), (x) => ["completed", "failed", "cancelled"].includes(x.status), { intervalMs: 700, limitMs: 10 * 60_000 });
  output.appendLine(`[workflow test]\n${formatExecution(ex)}`);
  output.show(true);
  return ex;
}

export function activate(context: vscode.ExtensionContext) {
  const output = vscode.window.createOutputChannel("AI Agent Builder");
  const skills = new SkillsProvider();
  const workflows = new WorkflowsProvider();
  const refresh = () => { skills.refresh(); workflows.refresh(); };
  context.subscriptions.push(
    output,
    vscode.window.registerTreeDataProvider("aiAgentBuilder.skills", skills),
    vscode.window.registerTreeDataProvider("aiAgentBuilder.workflows", workflows),
    vscode.workspace.registerTextDocumentContentProvider(SCHEME, {
      provideTextDocumentContent: async (uri) => {
        const [, vid, ...rest] = uri.path.split("/");
        try { return await client().file(vid, rest.join("/")); } catch (e) { return `Could not load ${rest.join("/")}: ${(e as Error).message}`; }
      },
    }),
    vscode.commands.registerCommand("aiAgentBuilder.refresh", refresh),
    vscode.commands.registerCommand("aiAgentBuilder.checkConnection", () => report(async () => {
      const r = await client().ready();
      const msg = `API ${r.status}: ${Object.entries(r.checks).map(([k, v]) => `${k} ${v ? "ok" : "unavailable"}`).join(", ")}`;
      void vscode.window.showInformationMessage(`AI Agent Builder — ${msg}`);
      return r;
    })),
    vscode.commands.registerCommand("aiAgentBuilder.generateSkill", (preset?: string) => report(async () => { const v = await generateSkill(output, typeof preset === "string" ? preset : undefined); refresh(); return v; })),
    vscode.commands.registerCommand("aiAgentBuilder.openSkill", (item?: SkillItem) => report(async () => {
      const s = await pickSkill(item);
      if (!s) return;
      const v = await client().version(s.latest!.id);
      const pick = v.files.length === 1 ? v.files[0].path : (await vscode.window.showQuickPick(v.files.map((f) => f.path), { placeHolder: `${v.slug}@${v.version} (${v.status})` }));
      if (pick) await openFile(v.id, pick);
    })),
    vscode.commands.registerCommand("aiAgentBuilder.validateSkill", (item?: SkillItem) => report(async () => {
      const s = await pickSkill(item);
      if (!s) return;
      const r = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: `Validating ${s.slug} (sandbox)…` }, () => client().validate(s.latest!.id));
      const sm = r.report.summary ?? {};
      void vscode.window.showInformationMessage(`${s.slug}@${s.latest!.version}: ${r.status} — tests ${sm.tests_passed ?? 0}/${sm.tests_total ?? 0}, eval cases ${sm.evals_passed ?? 0}/${sm.evals_total ?? 0}`);
      refresh();
      return r;
    })),
    vscode.commands.registerCommand("aiAgentBuilder.installSkill", (item?: SkillItem, versionId?: string) =>
      report(async () => installSkill(output, item, typeof versionId === "string" ? versionId : undefined))),
    vscode.commands.registerCommand("aiAgentBuilder.analyzeWorkspace", () => report(async () => {
      const root = workspaceRoot();
      if (!root) return;
      const a = await client().analyze(root);
      const msg = `Languages: ${a.languages.join(", ") || "none detected"} · Frameworks: ${a.frameworks.join(", ") || "none detected"} · Git: ${a.git ? `${a.git.branch}${a.git.dirty ? " (uncommitted changes)" : ""}` : "not a repository"}`;
      output.appendLine(`[analyze] ${root}\n  ${msg}`);
      void vscode.window.showInformationMessage(msg);
      return a;
    })),
    vscode.commands.registerCommand("aiAgentBuilder.testWorkflow", (item?: WorkflowItem, preset?: { id: string; input: unknown }) =>
      report(async () => runWorkflowTest(output, item, preset))),
    vscode.commands.registerCommand("aiAgentBuilder.openStudio", (item?: WorkflowItem) =>
      vscode.env.openExternal(vscode.Uri.parse(`${studioUrl()}/#/${item?.workflow ? `workflows/${item.workflow.id}` : "overview"}`))),
  );
  return { skills, workflows, output };
}

export function deactivate() { /* nothing to clean up: subscriptions are disposed by VS Code */ }
