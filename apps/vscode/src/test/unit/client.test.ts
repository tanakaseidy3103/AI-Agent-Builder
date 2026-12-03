/** Client unit tests against a REAL local HTTP server (node:http). No VS Code needed. Run: npm test -w apps/vscode */
import assert from "node:assert/strict";
import { createServer, type Server } from "node:http";
import { after, before, test } from "node:test";
import { ApiError, Client, checkApiUrl, formatExecution, formatPlan } from "../../client";

let server: Server;
let base = "";
const seen: { method: string; url: string; body: string }[] = [];

before(async () => {
  server = createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      seen.push({ method: req.method!, url: req.url!, body });
      const send = (status: number, data: unknown, type = "application/json") => {
        res.writeHead(status, { "content-type": type });
        res.end(typeof data === "string" ? data : JSON.stringify(data));
      };
      if (req.url === "/health") return send(200, { status: "ok" });
      if (req.url === "/studio/versions/v1/files/manifest.json") return send(200, '{\n  "id": "x"\n}\n', "text/plain");
      if (req.url === "/studio/versions/v1/files/scripts/main%20file.py") return send(200, "def run(d): ...", "text/plain");
      if (req.url === "/studio/skills/generate") return send(422, { detail: [{ loc: ["body", "prompt"], msg: "too short" }] });
      if (req.url === "/studio/workflows/w/executions") return send(409, { detail: { message: "version 1 is not valid now", report: {} } });
      if (req.url === "/studio/jobs/j") return send(200, { id: "j", status: seen.filter((s) => s.url === "/studio/jobs/j").length >= 3 ? "completed" : "generating" });
      if (req.url === "/slow") return setTimeout(() => send(200, {}), 500);
      return send(404, { detail: "not found" });
    });
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  base = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
});
after(() => server.close());

test("only a local API is accepted: workspace paths and code never go to another host", () => {
  assert.equal(checkApiUrl("http://127.0.0.1:8000").hostname, "127.0.0.1");
  assert.equal(checkApiUrl("http://localhost:8000/").hostname, "localhost");
  assert.throws(() => checkApiUrl("https://example.com"), /must point to this machine/);
  assert.throws(() => checkApiUrl("http://127.0.0.1.evil.example"), /must point to this machine/);
  assert.throws(() => checkApiUrl("file:///etc/passwd"), /http\(s\)/);
  assert.throws(() => checkApiUrl("not a url"), /not a URL/);
  assert.throws(() => new Client("http://10.0.0.5:8000"), ApiError);
});

test("requests, raw file text and the server's error messages", async () => {
  const c = new Client(base);
  assert.deepEqual(await c.health(), { status: "ok" });
  assert.equal(await c.file("v1", "manifest.json"), '{\n  "id": "x"\n}\n');              // text as stored, not parsed
  assert.equal(await c.file("v1", "scripts/main file.py"), "def run(d): ...");            // path segments encoded
  await assert.rejects(c.generate("short"), (e: ApiError) => e.status === 422 && /too short/.test(e.message));
  await assert.rejects(c.runWorkflow("w", {}), (e: ApiError) => e.status === 409 && e.message === "version 1 is not valid now");
  await assert.rejects(c.skills(), (e: ApiError) => e.status === 404 && e.message === "not found");
  const gen = seen.find((s) => s.url === "/studio/skills/generate")!;
  assert.deepEqual(JSON.parse(gen.body), { prompt: "short", kind: "auto" });
});

test("unreachable API and timeouts are explained, not thrown raw", async () => {
  const closed = new Client("http://127.0.0.1:9");
  await assert.rejects(closed.health(), (e: ApiError) => e.status === 0 && /not reachable at http:\/\/127\.0\.0\.1:9/.test(e.message) && /uvicorn/.test(e.message));
  const impatient = new Client(base, 100);
  await assert.rejects(impatient.request("GET", "/slow"), /timed out after 0.1s/);
});

test("waitFor polls until done, and gives up honestly", async () => {
  const c = new Client(base);
  const ticks: string[] = [];
  const j = await c.waitFor(() => c.job("j"), (x) => x.status === "completed", { intervalMs: 10, onTick: (x) => ticks.push(x.status) });
  assert.equal(j.status, "completed");
  assert.deepEqual(ticks, ["generating", "generating", "completed"]);
  await assert.rejects(c.waitFor(async () => 1, () => false, { intervalMs: 5, limitMs: 20 }), /still not finished/);
  await assert.rejects(c.waitFor(async () => 1, () => false, { intervalMs: 5, cancelled: () => true }), /keeps running on the server/);
});

test("execution and install plan texts show what really happened", () => {
  const text = formatExecution({ id: "x", workflow_name: "Orders", version: 2, mode: "test", status: "failed", output: null, duration_ms: 12,
    error: "node 'call' failed: HTTP 500", nodes: [
      { node_id: "start", type: "trigger", status: "completed", output: {}, error: null, mocked: false, duration_ms: 0, detail: {} },
      { node_id: "scan", type: "skill", status: "completed", output: {}, error: null, mocked: false, duration_ms: 950, detail: { skill: "python-code-analyzer@1.0.0" } },
      { node_id: "call", type: "http", status: "failed", output: null, error: "MOCKED response: HTTP 500", mocked: false, duration_ms: 1, detail: {} },
      { node_id: "mock", type: "http", status: "completed", output: {}, error: null, mocked: true, duration_ms: 1, detail: {} },
      { node_id: "late", type: "output", status: "skipped", output: null, error: null, mocked: false, duration_ms: 0, detail: {} }] });
  assert.match(text, /Orders v2 · test · failed · 12 ms/);
  assert.match(text, /scan \(skill\) \[python-code-analyzer@1\.0\.0\] 950 ms/);
  assert.match(text, /mock \(http\) \[MOCKED\]/);
  assert.match(text, /error: MOCKED response: HTTP 500/);
  assert.doesNotMatch(text, /late \(output\) .* ms/);
  assert.doesNotMatch(text, /output:/);                                                     // no output for a failed run
  const plan = formatPlan({ analysis: { root: "C:/p", languages: [], frameworks: [], git: null }, target: "cursor", dest: ".cursor/skills/x",
    files: [{ path: ".cursor/skills/x/SKILL.md", bytes: 10 }], conflicts: [], blockers: ["the git working tree has uncommitted changes"], branch: null, token: "t" });
  assert.match(plan, /Creates 1 file\(s\) under \.cursor\/skills\/x\. Nothing existing is modified\./);
  assert.match(plan, /BLOCKED: the git working tree has uncommitted changes/);
});
