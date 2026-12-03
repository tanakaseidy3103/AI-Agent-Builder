/** Workflow UI against a MOCKED API (fetch stub). Proves the interface sends the right requests and shows what the API
 * returns; the real API, runtime and validator are covered by the backend tests and the Playwright E2E. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "../App";
import { LangProvider } from "../i18n";

vi.setConfig({ testTimeout: 15_000 });

class RO { observe() {} unobserve() {} disconnect() {} }
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const REPORT = (status: "valid" | "invalid", checks: unknown[] = []) => ({
  status, layers: { static: status === "valid" ? "pass" : "fail", security: "pass", execution: "not_run", approval: "not_approved" },
  runnable: { test: status === "valid", run: status === "valid" }, checks, summary: { passed: 3, failed: status === "valid" ? 0 : checks.length, warnings: 0 },
  note: "Static and security checks only.",
});
const CATALOG = { nodes: ["trigger", "skill", "ai", "transform", "condition", "http", "database", "notify", "output"].map((t) => ({ type: t, label: t, group: "g", description: t, status: "implemented" })),
  not_implemented: ["loop"], http_allowlist: [], limits: { timeout_s: 120, node_output_bytes: 1000, concurrent_runs: 4 } };
const DRAFT = { name: "Order intake", explanation: "Saves the order, then notifies sales.", model: "fake:scripted (MOCKED LLM)", saved: false, repaired: false,
  report: REPORT("valid"), definition: { format_version: 1, nodes: [
    { id: "start", type: "trigger", config: { kind: "manual" }, position: { x: 0, y: 0 } },
    { id: "save", type: "database", config: { operation: "put", collection: "orders", key: "{{input.id}}", value: "{{input}}" }, position: { x: 200, y: 0 } },
    { id: "call", type: "http", config: { method: "GET", url: "https://crm.example.com/x", mock_response: { status: 200, body: { ok: true } } }, position: { x: 400, y: 0 } }],
  edges: [{ id: "e1", source: "start", target: "save", source_handle: null }, { id: "e2", source: "save", target: "call", source_handle: null }] } };

let calls: { url: string; method: string; body: unknown }[] = [];
let saved = false;
let polls = 0;

function router(url: string, init?: RequestInit) {
  const method = init?.method ?? "GET";
  const body = init?.body ? JSON.parse(String(init.body)) : undefined;
  calls.push({ url, method, body });
  if (url === "/api/studio/workflows/catalog") return json(CATALOG);
  if (url === "/api/studio/workflows/validate") {
    const d = body.definition;
    const lonely = d.nodes.filter((n: { id: string; type: string }) => n.type !== "trigger" && !d.edges.some((e: { target: string }) => e.target === n.id));
    return json(lonely.length ? REPORT("invalid", lonely.map((n: { id: string }) => ({ id: "graph.reachable", layer: "static", status: "fail", message: `not connected to the trigger: ${n.id}`, node: n.id }))) : REPORT("valid"));
  }
  if (url === "/api/studio/workflows" && method === "GET") return json(saved ? [{ id: "w1", name: "Order intake", description: "", created_at: "2026-12-03T00:00:00Z", updated_at: "2026-12-03T00:00:00Z", versions: 1,
    latest: { id: "v1", workflow_id: "w1", version: 1, status: "valid", source: "ai", note: null, approved_at: null, created_at: "2026-12-03T00:00:00Z" }, last_execution: null }] : []);
  if (url === "/api/studio/workflows/generate") return json(DRAFT);
  if (url === "/api/studio/workflows" && method === "POST") {
    saved = true;
    return json({ id: "w1", name: body.name, versions: 1, version: { id: "v1", workflow_id: "w1", version: 1, status: "valid", source: body.source, approved_at: null, definition: body.definition, report: REPORT("valid") } }, 201);
  }
  if (url === "/api/studio/workflows/w1") return json({ id: "w1", name: "Order intake", description: "", versions: 1, created_at: "x", updated_at: "x", latest: null, last_execution: null,
    history: [{ id: "v1", workflow_id: "w1", version: 1, status: "valid", source: "ai", note: null, approved_at: null, created_at: "2026-12-03T00:00:00Z" }],
    version: { id: "v1", workflow_id: "w1", version: 1, status: "valid", source: "ai", approved_at: null, definition: DRAFT.definition, report: REPORT("valid"), prompt: null } });
  if (url === "/api/studio/workflows/w1/executions" && method === "POST") return json({ id: "x1", status: "queued", mode: body.mode }, 202);
  if (url === "/api/studio/executions/x1") {
    polls++;
    const done = polls > 1;
    return json({ id: "x1", workflow_id: "w1", workflow_name: "Order intake", version: 1, mode: "test", status: done ? "completed" : "running", input: { id: "A1" },
      output: done ? { status: 200, body: { ok: true } } : null, error: null, cancel_requested: false, retry_of: null, created_at: "2026-12-03T00:00:00Z", started_at: null, finished_at: null,
      duration_ms: done ? 42 : null, notifications: [], nodes: done ? [
        { node_id: "start", type: "trigger", status: "completed", input: {}, output: { id: "A1" }, error: null, mocked: false, detail: {}, started_at: "x", duration_ms: 0 },
        { node_id: "save", type: "database", status: "completed", input: {}, output: { saved: true }, error: null, mocked: false, detail: { namespace: "test" }, started_at: "x", duration_ms: 3 },
        { node_id: "call", type: "http", status: "completed", input: {}, output: { status: 200, body: { ok: true } }, error: null, mocked: true, detail: { mocked: true }, started_at: "x", duration_ms: 1 }] : [] });
  }
  if (url === "/api/studio/skills") return json([]);
  if (url === "/api/studio/jobs" || url === "/api/studio/agents" || url === "/api/studio/evaluations") return json([]);
  if (url === "/api/health") return json({ status: "ok" });
  if (url === "/api/studio/models") return json({ default: "m", installed: ["m"], error: null });
  return json({ detail: `unmocked ${method} ${url}` }, 404);
}

beforeEach(() => {
  calls = []; saved = false; polls = 0;
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => router(url, init)));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function renderAt(hash: string) {
  window.location.hash = hash;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><LangProvider lang="en"><App /></LangProvider></QueryClientProvider>);
}

it("empty list offers blank, AI and import starts; the sidebar links to Workflows and Executions", async () => {
  renderAt("#/workflows");
  expect(await screen.findByText("No workflows yet")).toBeTruthy();
  for (const name of ["New workflow", "Describe it to the AI", "Import JSON (native or n8n)"]) expect(screen.getByRole("button", { name: new RegExp(name.replace(/[()]/g, "\\$&")) })).toBeTruthy();
  const nav = screen.getByRole("complementary", { name: "Sidebar" });
  expect(within(nav).getByRole("link", { name: /Workflows/ }).getAttribute("href")).toBe("#/workflows");
  expect(within(nav).getByRole("link", { name: /Executions/ }).getAttribute("href")).toBe("#/executions");
});

it("manual editing: add nodes, connect them with the form, see live validation, save a version", async () => {
  renderAt("#/workflows/new");
  fireEvent.click(await screen.findByTestId("add-transform"));
  expect((screen.getByLabelText("Nodes") as HTMLSelectElement).value).toBe("transform");          // new node selected
  await waitFor(() => expect(screen.getByTestId("wf-status").dataset.status).toBe("invalid"));        // not connected yet
  fireEvent.click(screen.getByRole("tab", { name: /Validation/ }));
  expect(await screen.findByText(/not connected to the trigger: transform/)).toBeTruthy();
  fireEvent.click(screen.getByRole("tab", { name: /^Node/ }));
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "start" } });
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "transform" } });
  fireEvent.click(screen.getByRole("button", { name: "Add connection" }));
  expect(screen.getByText("start → transform")).toBeTruthy();
  await waitFor(() => expect(screen.getByTestId("wf-status").dataset.status).toBe("valid"));
  // a connection into the trigger is refused locally with the reason
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "transform" } });
  expect(within(screen.getByLabelText("To")).queryByRole("option", { name: "start" })).toBeNull();  // the trigger is not offered as a target
  // invalid JSON in the config is reported and not saved
  const out = screen.getByLabelText("New object (JSON)");
  fireEvent.change(out, { target: { value: "{ broken" } });
  expect(screen.getByRole("alert").textContent).toMatch(/Not valid JSON/);
  fireEvent.change(out, { target: { value: '{"total": "{{input.total}}"}' } });
  fireEvent.change(screen.getByLabelText("Workflow name"), { target: { value: "Totals" } });
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await screen.findByText("Saved version 1.");
  const post = calls.find((c) => c.url === "/api/studio/workflows" && c.method === "POST")!;
  const body = post.body as { name: string; source: string; definition: { nodes: { id: string; config: unknown }[]; edges: unknown[] } };
  expect(body.name).toBe("Totals");
  expect(body.source).toBe("manual");
  expect(body.definition.nodes.find((n) => n.id === "transform")!.config).toEqual({ output: { total: "{{input.total}}" } });
  expect(body.definition.edges).toEqual([{ id: "e1", source: "start", target: "transform", source_handle: null }]);
});

it("AI draft: explanation and model are shown, it is not saved until the user saves, then a test run shows node results and MOCKED nodes", async () => {
  renderAt("#/workflows/new/ai");
  fireEvent.change(await screen.findByLabelText("Describe the automation"), { target: { value: "When an order arrives, save it and call the CRM." } });
  fireEvent.click(screen.getByRole("button", { name: /Generate draft/ }));
  const info = await screen.findByTestId("draft-info");
  expect(info.textContent).toContain("Saves the order, then notifies sales.");
  expect(info.textContent).toContain("fake:scripted (MOCKED LLM)");
  expect(calls.some((c) => c.url === "/api/studio/workflows" && c.method === "POST")).toBe(false);   // nothing saved yet
  expect((screen.getByLabelText("Workflow name") as HTMLInputElement).value).toBe("Order intake");
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await screen.findByText("Saved version 1.");
  expect((calls.find((c) => c.url === "/api/studio/workflows" && c.method === "POST")!.body as { source: string; prompt: string }))
    .toMatchObject({ source: "ai", prompt: "When an order arrives, save it and call the CRM." });

  fireEvent.click(screen.getByRole("tab", { name: "Test run" }));
  fireEvent.change(screen.getByLabelText("Sample input (JSON)"), { target: { value: '{"id": "A1"}' } });
  fireEvent.change(screen.getByLabelText("Expected output (optional JSON)"), { target: { value: '{"body": {"ok": true}, "status": 200}' } });
  fireEvent.click(screen.getByRole("button", { name: "Run test" }));
  await waitFor(() => expect(screen.getByTestId("execution").dataset.status).toBe("completed"), { timeout: 5000 });
  expect(calls.find((c) => c.url === "/api/studio/workflows/w1/executions")!.body).toEqual({ input: { id: "A1" }, mode: "test", version: 1 });
  expect(screen.getByTestId("run-call").dataset.status).toBe("completed");
  expect(within(screen.getByTestId("run-call")).getByText("MOCKED")).toBeTruthy();
  expect(within(screen.getByTestId("run-save")).queryByText("MOCKED")).toBeNull();
  expect(screen.getByTestId("expected-compare").dataset.match).toBe("true");
  expect(screen.getByRole("button", { name: "Run (production)" }).hasAttribute("disabled")).toBe(true); // not approved
});

it("a model failure is shown with the server's message", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) =>
    url === "/api/studio/workflows/generate" ? json({ detail: "model unavailable: connection refused" }, 503) : router(url, init)));
  renderAt("#/workflows/new/ai");
  fireEvent.change(await screen.findByLabelText("Describe the automation"), { target: { value: "Something long enough to send" } });
  fireEvent.click(screen.getByRole("button", { name: /Generate draft/ }));
  expect(await screen.findByText(/model unavailable: connection refused/)).toBeTruthy();
});
