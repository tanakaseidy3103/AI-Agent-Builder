/** Runs INSIDE a real VS Code (extension host), launched by runIntegration.ts, against the real local API.
 * The only stand-in is the user's click: dialog functions are replaced with the answer a user would give. */
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import * as vscode from "vscode";
import { Client } from "../../client";

const COMMANDS = ["refresh", "checkConnection", "generateSkill", "openSkill", "validateSkill", "installSkill", "analyzeWorkspace",
  "testWorkflow", "openStudio"].map((c) => `aiAgentBuilder.${c}`);

type Answers = { pick?: (items: readonly unknown[]) => unknown; warning?: string | undefined; info?: string | undefined };
function answer(a: Answers) {
  const w = vscode.window as unknown as Record<string, unknown>;
  const saved = { showQuickPick: w.showQuickPick, showWarningMessage: w.showWarningMessage, showInformationMessage: w.showInformationMessage };
  const shown: string[] = [];
  w.showQuickPick = async (items: readonly unknown[] | Thenable<readonly unknown[]>) => a.pick?.(await items);
  w.showWarningMessage = async (msg: string, ...rest: unknown[]) => {
    const opts = rest[0] as { detail?: string } | undefined;
    shown.push(`${msg}\n${opts?.detail ?? ""}`);
    return a.warning;
  };
  w.showInformationMessage = async (msg: string) => { shown.push(msg); return a.info; };
  return { shown, restore: () => Object.assign(w, saved) };
}

async function step(name: string, fn: () => Promise<void>, log: string[]) {
  try { await fn(); log.push(`PASS ${name}`); } catch (e) { log.push(`FAIL ${name}: ${(e as Error).message}`); throw e; }
}

export async function run(): Promise<void> {
  const log: string[] = [];
  const root = vscode.workspace.workspaceFolders![0].uri.fsPath;
  const api = new Client(process.env.AAB_TEST_API ?? "http://127.0.0.1:8000");
  try {
    const ext = vscode.extensions.getExtension("ai-agent-builder-local.ai-agent-builder-vscode")!;
    const exports = await ext.activate() as { skills: { getChildren(): Promise<vscode.TreeItem[]> }; workflows: { getChildren(): Promise<vscode.TreeItem[]> } };

    await step("all commands are registered", async () => {
      const all = await vscode.commands.getCommands(true);
      for (const c of COMMANDS) assert.ok(all.includes(c), c);
    }, log);

    await step("check connection reports the backend's real readiness", async () => {
      const ui = answer({});
      try {
        const r = await vscode.commands.executeCommand<{ status: string }>("aiAgentBuilder.checkConnection");
        assert.equal(r.status, "ready");
        assert.match(ui.shown[0], /API ready: database ok, sandbox ok, model ok/);
      } finally { ui.restore(); }
    }, log);

    const ref = (await api.skills()).find((s) => s.slug === "python-code-analyzer");
    await step("the Skills view lists stored Skills with version and status", async () => {
      const items = await exports.skills.getChildren();
      const item = items.find((i) => i.label === "python-code-analyzer");
      assert.ok(item, `tree: ${items.map((i) => i.label).join(", ")}`);
      assert.equal(item!.description, "1.0.0 · verified");
    }, log);

    await step("a Skill file opens read-only from the API", async () => {
      const doc = await vscode.workspace.openTextDocument(vscode.Uri.from({ scheme: "aab", path: `/${ref!.latest!.id}/SKILL.md` }));
      assert.match(doc.getText(), /^---\nname: python-code-analyzer/);
      const manifest = await vscode.workspace.openTextDocument(vscode.Uri.from({ scheme: "aab", path: `/${ref!.latest!.id}/manifest.json` }));
      assert.equal(JSON.parse(manifest.getText()).id, "python-code-analyzer");
    }, log);

    await step("workspace analysis detects the project", async () => {
      const ui = answer({});
      try {
        const a = await vscode.commands.executeCommand<{ languages: string[] }>("aiAgentBuilder.analyzeWorkspace");
        assert.deepEqual(a.languages, ["Python"]);
      } finally { ui.restore(); }
    }, log);

    await step("install: the exact plan is shown, refusing writes nothing", async () => {
      const ui = answer({ pick: (items) => (items as { target: string }[]).find((t) => t.target === "codex"), warning: undefined });
      try {
        await vscode.commands.executeCommand("aiAgentBuilder.installSkill", undefined, ref!.latest!.id);
        assert.match(ui.shown[0], /Creates \d+ file\(s\) under \.agents\/skills\/python-code-analyzer\. Nothing existing is modified\./);
        assert.equal(existsSync(join(root, ".agents")), false);
      } finally { ui.restore(); }
    }, log);

    await step("install: approving writes exactly the planned files; a second install is blocked", async () => {
      let ui = answer({ pick: (items) => (items as { target: string }[]).find((t) => t.target === "cursor"),
        warning: undefined });
      try {
        const plan = await api.installPlan(ref!.latest!.id, root, "cursor");
        ui.restore();
        ui = answer({ pick: (items) => (items as { target: string }[]).find((t) => t.target === "cursor"), warning: `Approve and create ${plan.files.length} files` });
        const r = await vscode.commands.executeCommand<{ created: string[] }>("aiAgentBuilder.installSkill", undefined, ref!.latest!.id);
        assert.equal(r.created.length, plan.files.length);
        assert.match(readFileSync(join(root, ".cursor", "skills", "python-code-analyzer", "SKILL.md"), "utf8"), /^---\nname: python-code-analyzer/);
        ui.restore();
        ui = answer({ pick: (items) => (items as { target: string }[]).find((t) => t.target === "cursor"), warning: "Approve and create 99 files" });
        const again = await vscode.commands.executeCommand<{ blockers: string[] }>("aiAgentBuilder.installSkill", undefined, ref!.latest!.id);
        assert.match(again.blockers[0], /already exists/);
      } finally { ui.restore(); }
    }, log);

    await step("generate a Skill from VS Code (MOCKED LLM server; real pipeline and sandbox)", async () => {
      const ui = answer({ info: undefined });
      try {
        const vid = await vscode.commands.executeCommand<string>("aiAgentBuilder.generateSkill", "Create a Skill that finds Python bugs in source files.");
        const v = await api.version(vid);
        assert.equal(v.slug.startsWith("python-bug-finder"), true);
        assert.equal(v.status, "verified");
        assert.match(ui.shown[0], /python-bug-finder(-\d+)?@0\.1\.0 is verified/);
      } finally { ui.restore(); }
    }, log);

    await step("test-run a workflow and get node-level results", async () => {
      const w = (await api.workflows()).find((x) => x.name === "VS Code test flow" && x.latest?.status === "valid");
      assert.ok(w, "a valid workflow must exist (created by the runner)");
      const ex = await vscode.commands.executeCommand<{ status: string; nodes: { node_id: string; status: string }[] }>(
        "aiAgentBuilder.testWorkflow", undefined, { id: w!.id, input: { total: 7 } });
      assert.equal(ex.status, "completed");
      assert.deepEqual(ex.nodes.map((n) => n.status), ["completed", "completed", "completed"]);
    }, log);

    await step("a non-local API URL is refused before any request", async () => {
      const cfg = vscode.workspace.getConfiguration("aiAgentBuilder");
      await cfg.update("apiUrl", "https://example.com", vscode.ConfigurationTarget.Global);
      try {
        const items = await exports.skills.getChildren();
        assert.equal(items[0].label, "API not reachable — click to retry");
        assert.match(String(items[0].tooltip), /must point to this machine/);
      } finally { await cfg.update("apiUrl", undefined, vscode.ConfigurationTarget.Global); }
    }, log);
  } finally {
    console.log(`\nAI Agent Builder extension — integration results (VS Code ${vscode.version}):\n${log.join("\n")}\n`);
  }
}
