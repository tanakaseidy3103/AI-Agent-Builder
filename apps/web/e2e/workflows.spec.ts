/**
 * Workflow journeys in the REAL app: Vite → FastAPI → SQLite (mock server) → workflow runtime → Docker sandbox.
 * The ONLY mock is the model (scripts/e2e_mock_server.py, ScriptedProvider, shown as "fake:scripted (MOCKED LLM)"):
 * the AI workflow draft is scripted. Validation, execution, the Skill (python-code-analyzer, human-written reference,
 * run in the Docker sandbox), records, notifications, approval and export are real.
 *   apps/api> python scripts/e2e_mock_server.py        apps/web> npx playwright test workflows --project=desktop
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { expect, test, type Page } from "@playwright/test";

const SHOTS = join(resolve(process.cwd(), "../.."), "test-results", "screenshots");
const BUGGY = { "app/buggy.py": "def load(path, cache={}):\n    try:\n        return open(path).read()\n    except:\n        return None\n" };
const PROMPT = "When Python files are submitted, analyze them; if there are findings notify the dev team and store the review.";

test.describe.configure({ mode: "serial" });
test.skip(({ isMobile }) => isMobile, "viewports are set explicitly");
const state: { manual?: string; ai?: string } = {};

function watch(page: Page, allow: RegExp[] = []) {
  const problems: string[] = [];
  page.on("console", (m) => { if (m.type() === "error" && !allow.some((a) => a.test(m.text()))) problems.push(`console.error: ${m.text()}`); });
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("response", (r) => {
    const path = new URL(r.url()).pathname;
    if (r.status() >= 400 && !allow.some((a) => a.test(`${r.status()} ${path}`))) problems.push(`HTTP ${r.status()} ${r.request().method()} ${path}`);
  });
  return problems;
}
const shot = (page: Page, name: string) => page.screenshot({ path: join(SHOTS, `wf-${name}.png`), fullPage: true });
const connect = async (page: Page, from: string, to: string, out = "next") => {
  await page.getByRole("tab", { name: /^Node/ }).click();
  await page.getByLabel("From", { exact: true }).selectOption(from);
  await page.getByLabel("Output", { exact: true }).selectOption({ label: out });
  await page.getByLabel("To", { exact: true }).selectOption(to);
  await page.getByRole("button", { name: "Add connection" }).click();
};

test.beforeAll(async ({ request }) => {
  const models = await (await request.get("/api/studio/models")).json() as { default: string };
  test.skip(models.default !== "fake:scripted", "the API on :8000 is not the mocked-LLM server (scripts/e2e_mock_server.py)");
  const seeded = await (await request.post("/api/studio/reference/seed")).json() as { slug: string; status: string }[];
  test.skip(seeded.find((s) => s.slug === "python-code-analyzer")?.status !== "verified", "Docker sandbox unavailable: the reference Skill is not verified");
  mkdirSync(SHOTS, { recursive: true });
});

test("4/7/8 · create a workflow by hand: add, connect, configure, validate live, save v1", async ({ page, request }) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/workflows");
  await page.getByRole("button", { name: "New workflow" }).click();
  await expect(page).toHaveURL(/#\/workflows\/new$/);
  await page.getByLabel("Workflow name").fill("Order totals <script>alert(1)</script>");  // stored and shown as text
  await page.getByTestId("add-transform").click();
  await expect(page.getByTestId("wf-status")).toHaveAttribute("data-status", "invalid");   // not connected yet: server says so
  await page.getByRole("tab", { name: /Validation/ }).click();
  await expect(page.getByText(/not connected to the trigger: transform/)).toBeVisible();
  await page.getByRole("tab", { name: /^Node/ }).click();
  await page.getByLabel("New object (JSON)").fill('{"total": "{{input.total}}", "items": "{{input.items}}"}');
  await page.getByTestId("add-output").click();
  await page.getByLabel("Workflow result (JSON)").fill('{"total": "{{nodes.transform.output.total}}"}');
  await connect(page, "start", "transform");
  await connect(page, "transform", "output");
  await expect(page.getByTestId("wf-status")).toHaveAttribute("data-status", "valid");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByText("Saved version 1.")).toBeVisible();
  await shot(page, "manual-saved");
  const list = await (await request.get("/api/studio/workflows")).json() as { id: string; name: string; latest: { status: string } }[];
  const w = list.find((x) => x.name.startsWith("Order totals"))!;
  expect(w.latest.status).toBe("valid");
  state.manual = w.id;
  const d = await (await request.get(`/api/studio/workflows/${w.id}`)).json();
  expect(d.version.definition.edges).toHaveLength(2);
  await page.goto("/#/workflows");
  await expect(page.getByRole("link", { name: "Order totals <script>alert(1)</script>" }).first()).toBeVisible(); // escaped, not executed
  expect(problems).toEqual([]);
});

test("5/6/7 · generate a workflow with AI (MOCKED LLM draft), edit it, save it", async ({ page, request }) => {
  const problems = watch(page);
  const count = async () => ((await (await request.get("/api/studio/workflows")).json()) as unknown[]).length;
  const before = await count();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/workflows");
  await page.getByRole("button", { name: "Describe it to the AI" }).click();
  await page.getByLabel("Describe the automation").fill(PROMPT);
  await page.getByRole("button", { name: /Generate draft/ }).click();
  const info = page.getByTestId("draft-info");
  await expect(info).toContainText("python-code-analyzer Skill scans them");
  await expect(info).toContainText("fake:scripted (MOCKED LLM)");                     // the model is labelled as a mock
  await expect(page.getByTestId("wf-status")).toHaveAttribute("data-status", "valid");
  expect(await count()).toBe(before);                                                 // the draft is not saved yet
  // the editor opens the draft on its validation report; edit: rename a label and change the condition threshold
  await expect(page.getByTestId("wf-report")).toHaveAttribute("data-status", "valid");
  await page.getByRole("tab", { name: /^Node/ }).click();
  await page.getByLabel("Nodes").selectOption("has_issues");
  await page.getByLabel("Label", { exact: true }).fill("Findings found?");
  await page.getByLabel("Right value").fill("0");
  await page.getByLabel("Nodes").selectOption("alert");
  await page.getByLabel("Message").fill("Review needed: {{nodes.scan.output.count}} finding(s)");
  await shot(page, "ai-draft");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByText("Saved version 1.")).toBeVisible();
  const id = new URL(page.url()).hash.split("/")[2];
  const d = await (await request.get(`/api/studio/workflows/${id}`)).json();
  expect(d.version.source).toBe("ai");
  expect(d.version.prompt).toBe(PROMPT);
  expect(d.version.definition.nodes.find((n: { id: string }) => n.id === "alert").config.message).toContain("Review needed");
  state.ai = id;
  expect(problems).toEqual([]);
});

test("8 · validation catches a broken edit and the report explains it", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/#/workflows/${state.ai}`);
  await expect(page.getByTestId("wf-status")).toHaveAttribute("data-status", "valid");
  // a stored workflow opens fitted to the canvas (regression: it opened zoomed on the default trigger alone)
  for (const n of ["start", "scan", "has_issues", "alert", "store", "result"]) await expect(page.getByTestId(`node-${n}`)).toBeInViewport({ ratio: 0.99 });  // sub-pixel tolerance only
  await page.getByRole("button", { name: "Remove connection e6" }).click();         // the 'false' branch
  await page.getByRole("button", { name: "Remove connection e3" }).click();         // the 'true' branch
  await expect(page.getByTestId("wf-status")).toHaveAttribute("data-status", "invalid");
  await page.getByRole("tab", { name: /Validation/ }).click();
  await expect(page.getByTestId("wf-report")).toContainText("has no 'true' or 'false' branch");
  await expect(page.locator('[data-layer="static"]')).toContainText("fail");
  await shot(page, "invalid-report");
  await page.reload();                                                               // unsaved edits are discarded
  await expect(page.getByTestId("wf-status")).toHaveAttribute("data-status", "valid");
});

test("9/10/11 · test-run the workflow: a real Skill in the Docker sandbox, node results, notification, logs", async ({ page, request }) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/#/workflows/${state.ai}`);
  await page.getByRole("tab", { name: "Test run" }).click();
  await page.getByLabel("Sample input (JSON)").fill(JSON.stringify({ files: BUGGY, ticket: "T-1" }));
  await page.getByRole("button", { name: "Run test" }).click();
  await expect(page.getByTestId("execution")).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  for (const n of ["start", "scan", "has_issues", "alert", "store", "result"]) await expect(page.getByTestId(`run-${n}`)).toHaveAttribute("data-status", "completed");
  await expect(page.getByTestId("run-scan")).toContainText("python-code-analyzer@1.0.0");
  const ex = (await (await request.get(`/api/studio/workflows/${state.ai}/executions`)).json())[0];
  const detail = await (await request.get(`/api/studio/executions/${ex.id}`)).json();
  const scan = detail.nodes.find((n: { node_id: string }) => n.node_id === "scan");
  expect(scan.output.count).toBeGreaterThan(0);                                       // real analysis of real code
  expect(detail.output).toEqual({ findings: scan.output.count });
  expect(detail.notifications[0].message).toContain(`Review needed: ${scan.output.count} finding(s)`);
  await shot(page, "test-run");
  await page.goto(`/#/executions/${ex.id}`);
  await expect(page.getByTestId("execution")).toHaveAttribute("data-status", "completed");
  await expect(page.getByRole("region", { name: "Notifications" })).toContainText("Review needed");
  expect(problems).toEqual([]);
});

test("12/13 · a failed execution explains why and can be retried", async ({ page, request }) => {
  const problems = watch(page, [/^409 /]);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/#/workflows/${state.ai}`);
  await page.getByRole("tab", { name: "Test run" }).click();
  await page.getByLabel("Sample input (JSON)").fill('{"files": "not an object", "ticket": "T-2"}');
  await page.getByRole("button", { name: "Run test" }).click();
  await expect(page.getByTestId("execution")).toHaveAttribute("data-status", "failed", { timeout: 60_000 });
  await expect(page.getByTestId("execution")).toContainText("node 'scan' failed");
  await expect(page.getByTestId("run-scan")).toHaveAttribute("data-status", "failed");
  await expect(page.getByTestId("run-scan")).toContainText("input_schema");
  await page.getByRole("button", { name: "Retry" }).click();
  await expect.poll(async () => {
    const all = await (await request.get(`/api/studio/workflows/${state.ai}/executions`)).json() as { retry_of: string | null; status: string }[];
    return all.filter((e) => e.retry_of).map((e) => e.status);
  }, { timeout: 30_000 }).toEqual(["failed"]);                                         // same bad input: honestly fails again
  await page.goto("/#/executions");
  await page.getByLabel("Status").selectOption("failed");
  const failedRuns = (await (await request.get("/api/studio/executions?status=failed")).json()) as unknown[];
  expect(failedRuns.length).toBeGreaterThanOrEqual(2);                               // the failure and its retry
  await expect(page.getByRole("list", { name: "Executions" }).getByRole("listitem")).toHaveCount(failedRuns.length);
  expect(problems).toEqual([]);
});

test("14 · versions: save v2, view v1, approve, production run; export for n8n without credentials", async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/#/workflows/${state.ai}`);
  await page.getByLabel("Nodes").selectOption("result");
  await page.getByLabel("Workflow result (JSON)").fill('{"findings": "{{nodes.scan.output.count}}", "ticket": "{{input.ticket}}"}');
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByText("Saved version 2.")).toBeVisible();
  await page.getByRole("tab", { name: /Version/ }).click();
  await page.getByRole("button", { name: /v1/ }).click();
  await expect(page.getByText("You are viewing version 1.")).toBeVisible();
  await page.getByRole("button", { name: /v2/ }).click();
  await expect(page.getByRole("button", { name: "Run (production)" })).toHaveCount(0);  // only on the Test tab
  await page.getByRole("button", { name: "Approve for production" }).click();
  await expect(page.getByText("Approved for production runs")).toBeVisible();
  await page.getByRole("tab", { name: "Test run" }).click();
  await page.getByLabel("Sample input (JSON)").fill(JSON.stringify({ files: { "ok.py": "x = 1\n" }, ticket: "T-3" }));
  await page.getByRole("button", { name: "Run (production)" }).click();
  await expect(page.getByTestId("execution")).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  await expect(page.getByTestId("execution")).toContainText("Production");
  await expect(page.getByTestId("run-alert")).toHaveAttribute("data-status", "skipped");   // clean code: false branch
  const runs = await (await request.get(`/api/studio/workflows/${state.ai}/executions`)).json() as { mode: string; version: number }[];
  expect(runs[0]).toMatchObject({ mode: "run", version: 2 });
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export for n8n" }).click()]);
  const doc = JSON.parse(readFileSync(await dl.path(), "utf8"));
  expect(doc.nodes.find((n: { name: string }) => n.name === "Analyze Python").parameters.url).toMatch(/\/v1\/skills\/python-code-analyzer\/run$/);
  expect(JSON.stringify(doc)).not.toMatch(/aab_[A-Za-z0-9_-]{10}|Bearer |"credentials"/);
  await shot(page, "approved-run");
});

test("import an n8n workflow from a file: mapped, refused and reviewed parts are shown", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const file = join(SHOTS, "..", "n8n-sample.json");
  writeFileSync(file, JSON.stringify({ name: "From n8n", nodes: [
    { name: "Start", type: "n8n-nodes-base.manualTrigger", parameters: {}, position: [0, 0] },
    { name: "Shape", type: "n8n-nodes-base.set", parameters: { assignments: { assignments: [{ name: "id", value: "={{ $json.id }}" }] } }, position: [200, 0] },
    { name: "JS", type: "n8n-nodes-base.code", parameters: { jsCode: "return items" }, position: [400, 0] }],
    connections: { Start: { main: [[{ node: "Shape", type: "main", index: 0 }]] }, Shape: { main: [[{ node: "JS", type: "main", index: 0 }]] } } }));
  await page.goto("/#/workflows/new");
  await page.getByLabel("Choose a .json file").setInputFiles(file);
  const info = page.getByTestId("draft-info");
  await expect(info).toContainText("Imported draft (n8n)");
  await expect(info).toContainText("Shape → transform");
  await expect(info).toContainText("Not imported: JS");
  await expect(page.getByLabel("Workflow name")).toHaveValue("From n8n");
});

test("15 · responsive: workflow pages fit desktop, tablet and phone", async ({ page }) => {
  const problems = watch(page);
  for (const size of [{ width: 1366, height: 768 }, { width: 768, height: 1024 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(size);
    for (const route of ["workflows", `workflows/${state.ai}`, "executions", "overview"]) {
      await page.goto("about:blank");
      await page.goto(`/#/${route}`);
      await expect(page.locator("main")).not.toBeEmpty();
      await page.waitForTimeout(500);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, `${size.width}px ${route}`).toBeLessThanOrEqual(1);
      expect(await page.locator("h1:visible, h1.sr-only").count(), `${size.width}px ${route}: one h1`).toBeGreaterThanOrEqual(1);
    }
    await shot(page, `responsive-${size.width}`);
  }
  expect(problems).toEqual([]);
});

test("16/17 · permission boundaries and hostile inputs, through the real API", async ({ request }) => {
  const id = state.ai!;
  expect((await request.get("/api/studio/workflows", { headers: { origin: "https://evil.example" } })).status()).toBe(403);
  expect((await request.post(`/api/studio/workflows/${id}/executions`, { data: { input: {}, mode: "run", version: 1 } })).status()).toBe(409); // v1 not approved
  const big = await request.post(`/api/studio/workflows/${id}/executions`, { data: { input: { blob: "x".repeat(1_100_000) } } });
  expect([413, 422]).toContain(big.status());
  const evil = await request.post("/api/studio/workflows/validate", { data: { definition: { nodes: [
    { id: "start", type: "trigger" },
    { id: "x", type: "transform", config: { output: "{{__import__('os').system('echo pwned')}}" } },
    { id: "h", type: "http", config: { url: "http://169.254.169.254/latest/meta-data" } }],
    edges: [{ id: "a", source: "start", target: "x" }, { id: "b", source: "x", target: "h" }] } } });
  const report = await evil.json();
  expect(report.status).toBe("invalid");
  expect(JSON.stringify(report)).toContain("169.254.169.254 is not on WORKFLOW_HTTP_ALLOWLIST");
  const unknown = await request.post("/api/studio/workflows", { data: { name: "x", definition: { nodes: [{ id: "start", type: "shell", config: { cmd: "rm -rf /" } }] } } });
  expect(unknown.status()).toBe(201);
  expect((await unknown.json()).version.status).toBe("invalid");                     // stored as invalid, never runnable
  expect((await request.post(`/api/studio/workflows/${(await unknown.json()).id}/executions`, { data: { input: {} } })).status()).toBe(409);
});
