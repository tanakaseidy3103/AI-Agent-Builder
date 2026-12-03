/** Launches a real VS Code with this extension in development mode, in an ISOLATED profile (its own user-data and
 * extensions folders: the user's settings and extensions are not touched), on a throwaway Python project, and runs
 * integration/index.ts inside it. Needs the AI Agent Builder API on AAB_TEST_API (default http://127.0.0.1:8000),
 * normally the mocked-LLM server: apps/api/scripts/e2e_mock_server.py, with Docker running.
 *   VSCODE_PATH=<path to Code.exe or cursor.exe> npm run test:vscode -w apps/vscode   (omit VSCODE_PATH to download VS Code) */
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { runTests } from "@vscode/test-electron";
import { Client } from "../client";

async function main() {
  const apiUrl = process.env.AAB_TEST_API ?? "http://127.0.0.1:8000";
  const api = new Client(apiUrl);
  const models = await api.request<{ default: string }>("GET", "/studio/models");
  if (models.default !== "fake:scripted") throw new Error(`refusing to run: ${apiUrl} is not the mocked-LLM server (it would start real generations)`);
  await api.request("POST", "/studio/reference/seed");
  const flow = { nodes: [{ id: "start", type: "trigger" }, { id: "double", type: "transform", config: { output: { total: "{{input.total}}", doubled: false } } },
    { id: "done", type: "output", config: { output: "{{nodes.double.output}}" } }],
    edges: [{ id: "e1", source: "start", target: "double" }, { id: "e2", source: "double", target: "done" }] };
  await api.request("POST", "/studio/workflows", { name: "VS Code test flow", definition: flow });

  const project = mkdtempSync(join(tmpdir(), "aab-vscode-project-"));
  mkdirSync(join(project, "app"));
  writeFileSync(join(project, "pyproject.toml"), '[project]\nname = "demo"\nversion = "0.0.1"\n');
  writeFileSync(join(project, "app", "main.py"), "def f(items=[]):\n    return items\n");
  const isolated = mkdtempSync(join(tmpdir(), "aab-vscode-profile-"));

  await runTests({
    vscodeExecutablePath: process.env.VSCODE_PATH || undefined,
    extensionDevelopmentPath: resolve(__dirname, "..", ".."),
    extensionTestsPath: resolve(__dirname, "integration", "index"),
    extensionTestsEnv: { AAB_TEST_API: apiUrl },
    launchArgs: [project, "--disable-extensions", "--skip-welcome", "--skip-release-notes", "--disable-workspace-trust",
      `--user-data-dir=${join(isolated, "user-data")}`, `--extensions-dir=${join(isolated, "extensions")}`],
  });
}

main().catch((e) => { console.error(e); process.exit(1); });
