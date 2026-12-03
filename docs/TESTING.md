# Testing

Latest results: 2026-12-03 (below). Previous full run: 2026-11-06, branch `feature/phase1-compiler-reliability`, Docker 29, Ollama 0.40.14,
RTX 3050 6 GB. Every number below was produced by the commands in this file.

## Commands

```bash
docker compose up -d db                                      # Postgres on 127.0.0.1:5433 (needed by e2e and the API)
cd apps/api && .venv/Scripts/python.exe -m pytest -q         # backend (Docker needed for the real sandbox tests)
.venv/Scripts/python.exe -m alembic check                    # models vs migrations
cd ../.. && npm test && npm run build                        # web + contracts, tsc + production build
cd packages/sdk-python && PYTHONPATH=. ../../apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests
cd apps/web && npx playwright test                           # browser tests, desktop + mobile (reuses :5173 / :8000)
RUN_REAL_GENERATION=1 npx playwright test real-generation --project=desktop   # opt-in, minutes, real Ollama
npm run e2e:demo                                             # public Demo Mode build (needs ports 4173 and 8100 free)
cd apps/api && .venv/Scripts/python.exe -u scripts/e2e_real_ollama.py   # real model + sandbox + independent oracle
```

Use `.venv/Scripts/python.exe` directly; `uv run` intermittently stalled on this machine. If Docker is not running,
the real-sandbox tests are **skipped, not passed**. Check that the summary shows no "skipped".

**When Windows Smart App Control blocks the venv launcher** (`python.exe … blocked by an Application Control policy`):
run Python with the uv base interpreter and the venv's packages on `PYTHONPATH`, and point Playwright at it with
`AAB_PYTHON` (read by `playwright.config.ts`, `playwright.demo.config.ts` and `e2e/mock-workflow.spec.ts`):

```powershell
$env:PYTHONPATH = "$PWD\apps\api\.venv\Lib\site-packages"
$env:AAB_PYTHON = "$env:APPDATA\uv\python\cpython-3.12-windows-x86_64-none\python.exe"
```

## Results 2026-12-03, workflows + VS Code extension (latest)

Branch `feature/workflow-automation`. Windows 11, Docker 29.9.2, uv base interpreter (Smart App Control on, see above),
VS Code 1.148. **No real model generation was run** on this machine (owner's rule): every pipeline and workflow run used
FakeProvider or the scripted mocked-LLM servers, labelled `fake:scripted (MOCKED LLM)`. Real-model tests are listed as
BLOCKED below with the command to run them elsewhere.

| Suite | Command | Result |
|---|---|---|
| Backend (real Docker sandbox) | `python -m pytest -q` in `apps/api` | **454 passed**, 0 failed, 1 skipped (symlink privilege). Includes 54 workflow tests: validation 15, engine 15 (HTTP against a real local server), API 9, generator 6, n8n 5, runner 3 |
| Frontend unit + contracts + extension unit | `npm test` (all workspaces) | web **100 passed** (workflow UI 4, graph helpers 5), contracts **1**, VS Code client **5** |
| Type check + production build | `npm run build` | OK. Main bundle 145 KB gzip; workflow editor lazy chunk 94 KB gzip (React Flow loads only on that page) |
| Python SDK · UGREEN package | `pytest` | **6 passed** · **29 passed** |
| Migration 0005 on Postgres 17 (throwaway container) | `upgrade head`, `alembic check`, `downgrade 0004`, `upgrade head` | OK, no drift |
| Workflow concurrency on Postgres 17 | audit script, threads released together | 8 executions putting the same record key: **8/8 completed, 1 row** (created once, updated 7×). 6 concurrent version saves: **6/6 stored, consecutive** (first try: 5/6 with an honest 409 → retry limit raised) |
| Playwright local, desktop + mobile (real API, runtime, Docker sandbox; MOCKED LLM) | `npx playwright test` | **81 passed, 0 failed**, 45 skipped: opt-in real-Ollama/screenshot specs (5), two data-dependent tests (2), and desktop-only specs on the mobile project (38, incl. the 9 workflow journeys) |
| Playwright workflow journeys | `npx playwright test workflows --project=desktop` | **9 passed**: manual build, AI draft + edit, broken edit caught, test run with the real python-code-analyzer Skill in the sandbox, failure + retry, versions + approval + production run, n8n export/import, responsive 1366/768/390, API boundaries |
| Playwright Demo Mode | `npm run e2e:demo` | **16 passed**, 2 skipped (opt-in UX tour) |
| VS Code extension in real VS Code 1.148 (isolated profile) | `VSCODE_PATH=<Code.exe> npm run test:vscode -w apps/vscode` | **10/10 steps passed** |
| `.vsix` install | `code --install-extension ai-agent-builder.vsix --extensions-dir <tmp>` | installed (`ai-agent-builder-local.ai-agent-builder-vscode@0.1.0`) |
| GitHub Actions on the branch | `ci.yml`: api, sdk-python, web, **e2e** (new) | all green, including the new E2E job on a Linux runner |

BLOCKED (not run, not counted as passed):

| Test | Why | How to run it |
|---|---|---|
| Real Skill generation / real workflow generation with Ollama | the owner's rule: no real LLM generations on this laptop | `RUN_REAL_GENERATION=1 npx playwright test real-generation --project=desktop`; for workflows: start the API normally and use *Generate with AI* (`POST /studio/workflows/generate`) |
| Extension in Cursor | Cursor is not installed here | install the `.vsix` in Cursor and follow the manual check in `apps/vscode/README.md` |
| n8n against a running n8n | no n8n instance | import the exported JSON in n8n (Workflows → Import from file) |

## Results 2026-12-03, audit fixes

After the 2026-12 audit fixes (Skill identity, concurrent version allocation, static policy, CI triggers). Windows 11,
Docker 29.9.2, uv base interpreter as described above (Smart App Control on). No real model generation was run: every
pipeline run used FakeProvider or the scripted mocked-LLM servers.

| Suite | Command | Result |
|---|---|---|
| Backend (real Docker sandbox) | `python -m pytest -q` in `apps/api` | **400 passed**, 0 failed, 1 skipped (symlink test: needs a privilege this account lacks) |
| UGREEN Skill package | `python -m pytest hackathons/ugreen-2026/tests` | **29 passed** |
| Python SDK | `PYTHONPATH=. python -m pytest tests -q` in `packages/sdk-python` | **6 passed** |
| Frontend unit + contracts | `npm test` | **91 + 1 passed** |
| Type check + production build | `npm run build` | OK (137 KB gzip main JS) |
| Migrations, fresh Postgres 17 (throwaway container) | `alembic upgrade head && alembic check` | OK, "No new upgrade operations detected" |
| Migrations, existing data | `upgrade 0003` → insert a job → `upgrade head` → `downgrade -1` → `upgrade head` | OK; the existing row kept, `target_skill_id` NULL |
| Concurrent generation, Postgres 17, 4 threads released together | audit script (FakeProvider) | 4/4 new Skills stored with distinct slugs; 4/4 refinements stored as 0.2.0–0.5.0. With 3 attempts 1 of 4 failed, hence 10 |
| Playwright local, desktop + mobile (mocked LLM, real API and sandbox) | `npx playwright test` | **72 passed, 0 failed**, 36 skipped (opt-in real-Ollama/screenshot specs, two data-dependent tests, mobile duplicates of desktop-only specs) |
| Playwright Demo Mode, desktop + mobile | `npm run e2e:demo` | **16 passed**, 2 skipped (opt-in UX tour) |

## Results 2026-11-16

Windows 11, Docker 29.9.2, Ollama 0.40.16. On this machine a Windows Application Control policy blocks the
virtualenv launcher (`apps/api/.venv/Scripts/python.exe`) and the binary PostgreSQL driver, so Python suites ran
with the uv base interpreter and the locked dependencies on `PYTHONPATH` (installed outside the repository with
`UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%/aab-venv-api uv sync --frozen`):
`PYTHONPATH=<that env>/Lib/site-packages <uv python 3.12> -m pytest`. The code under test is unchanged.

| Suite | Command | Result |
|---|---|---|
| Backend (real Docker sandbox) | `python -m pytest -q` in `apps/api` | **330 passed**, 0 failed, 0 skipped |
| UGREEN Skill package | `python -m pytest hackathons/ugreen-2026/tests` | **29 passed** (official checker, ZIP, specification, required disclosure) |
| Python SDK | `PYTHONPATH=. python -m pytest tests -q` in `packages/sdk-python` | **6 passed** |
| Frontend unit | `npx vitest run` | **90 passed** |
| Type check + production build | `npm run build` | OK (137 KB gzip main JS) |
| Playwright local, desktop + mobile (mocked LLM, real API and sandbox) | `npx playwright test` | **69 passed, 1 failed, 2 did not run, 36 skipped**. The failure is environmental: `mock-workflow.spec.ts` step 5 runs the installed Skill with `apps/api/.venv/Scripts/python.exe`, which Windows blocks (`spawnSync … UNKNOWN`); the 2 "did not run" are the following steps of that serial test. It passed on 2026-11-14 |
| Playwright local, re-run 14:41 JST | `npx playwright test` (mocked-LLM API started with the base interpreter) | **72 passed, 0 failed**, 36 skipped. The environmental failure above did not recur |
| Playwright Demo Mode, desktop + mobile | `npm run e2e:demo` (same config, harness started with the base interpreter) | **16 passed**, 2 skipped (opt-in UX tour) |
| UGREEN official checker | `node <uliya-skill-kit>/scripts/check-skill.mjs hackathons/ugreen-2026/skill/nas-project-memory` | `static-pass`, 0 errors, 0 warnings |

## Results 2026-11-14, second round

After resolving the `api-test-planner` change (kept as version 1.1.0, see the README), seeding the demo examples
before the harness serves, retrying a locked folder rename on Windows, and sanitizing demo stage details and events.

| Suite | Result |
|---|---|
| Backend pytest | **315 passed**, 0 failed, 0 skipped |
| Frontend Vitest | 87 passed (11 files); `tsc` + production build OK |
| Playwright local (desktop + mobile; mocked LLM, real API and sandbox, started from an empty database) | **72 passed, 0 failed, 36 skipped** (opt-in real-model and evidence specs; 2 `real.spec.ts` checks that need a `validation_failed` Skill in the database) |
| Playwright demo, all specs incl. `demo.e2e.ts` (desktop + mobile) | **16 passed, 0 failed, 2 skipped** (UX tour, opt-in), on ports 8101/4174 (`DEMO_API_PORT`/`DEMO_WEB_PORT`) because 8100 was in use by a process outside these sessions |
| Production image (`apps/api/Dockerfile`) | built; runs as uid 10001, no `.env` inside, `/app` read-only for it, container `healthy` |
| Remote model proxy (`deploy/ollama-proxy.Caddyfile.example`) | in front of this machine's Ollama: no key / wrong key → 401, other API paths → 404, the app with `OLLAMA_API_KEY` listed models and got a chat answer |

## Results 2026-11-14, first round

Windows 11, Docker 29.9.2, Ollama 0.40.16 (`qwen2.5-coder:latest`, CPU), branch `audit/security-hardening`
(uncommitted work). Every number was produced by the commands above on that day.

| Suite | Result |
|---|---|
| Backend pytest | **307 passed, 2 failed**, 0 skipped. Both failures: the reference Skill `api-test-planner`, whose `scripts/main.py` has an uncommitted change made outside these sessions (adds a `no-auth` case for unsecured operations). With it, the Skill's own test `delete-items-id:no-auth` and 1 of 2 eval cases fail, so it is `validated`, not `verified`. The HEAD version passes 5/5 |
| Frontend Vitest | 87 passed (11 files) |
| Python SDK | 6 passed |
| `tsc` + production build | OK: 136 KB gzip main JS, 12 KB gzip lazy Skill Flow chunk, 9 KB gzip CSS |
| `alembic check` | no new upgrade operations |
| Playwright local (desktop + mobile; mocked LLM, real API and sandbox) | **71 passed, 2 failed, 35 skipped**. Failures: `real.spec.ts` "a verified reference Skill" on both projects, same cause as the backend failures (`api-test-planner` is `validated`). Skipped: opt-in real-model and evidence specs |
| Playwright demo, `skill-flow.e2e.ts` + UX tour (desktop + mobile) | **5 passed, 1 failed**, run on ports 8101/4174 because port 8100 was in use by a process outside these sessions. Failure: desktop "example Skill" timed out waiting for the examples, which the demo seeds in the background after start; on this loaded machine seeding took over 120 s. The same test passed on mobile |
| Playwright demo, `demo.e2e.ts` | **not run on the current code** (hard-codes port 8100, which was in use). Its last run, earlier on 2026-11-14 and before the backend quality fixes, passed 18/18 |
| Real generation with Ollama (`scripts/e2e_real_ollama.py`) | 4 runs, see [evidence](evidence/E2E_REAL_OLLAMA_2026-11-14.md): CSV headers `verified` but **wrong** on 2 of 6 oracle cases (false positive); TODO/FIXME in `data["files"]` `verified` and correct (oracle 3/3); after prompt fixes, two CSV runs honestly `validated` (own tests caught the bugs), still wrong on 2 of 6 oracle cases |

## Results 2026-11-06 (previous)

| Suite | Result |
|---|---|
| Backend pytest | **139 passed**, 0 skipped |
| Web unit (Vitest, mocked backend) | 7 passed |
| Contracts | 1 passed |
| Python SDK | 6 passed |
| Production build (`tsc` + `vite build`) | OK (≈95 KB gzip JS) |
| `alembic check` | no new upgrade operations |
| Playwright desktop + mobile | **22 passed**, 1 skipped (opt-in real generation) |
| Playwright real generation (opt-in, run once) | passed in 1.1 min: real Ollama + sandbox, honest `validated` outcome (evidence: `docs/evidence/screenshots/real-generation-outcome-llama.png`) |

## What each layer proves

| Layer | Mocks | Proves |
|---|---|---|
| `tests/test_validation.py`, `test_evaluation.py` | none (real Docker for sandbox cases) | static policy, schema checks, objective `verified`, negative controls |
| `tests/test_pipeline.py` | fake LLM, fake sandbox | pipeline order, repair loop, holdout secrecy, frozen tests, no-progress stop, regression for the PHPStan failure |
| `tests/test_sandbox.py` | none | network/env/FS isolation, timeout, forged-result defence |
| `tests/test_api.py` | fake LLM | routes, export rules, API keys, rate limit, Host allowlist |
| `tests/test_benchmark.py` | — | independent seeds, dedupe, Wilson CI, sleep prevention, suspend detection, resume |
| Vitest `AgentStudio.test.tsx` | intercepted fetch | chat flow, robots from events, validation explanations, Japanese UI |
| Playwright `ui-mocked.spec.ts` | intercepted `/api` | browser states, keyboard, overflow, console errors, mobile layout |
| Playwright `real.spec.ts` | **none** | verified reference Skill evidence + real ZIP, server-side export block (409), API key lifecycle, accessibility basics |
| Playwright `real-generation.spec.ts` | **none** | a real generation drives the Agent Office from persisted events and ends with an honest status |

## External E2E (real coding agents)

`apps/api/scripts/e2e_external.py --target claude-code|codex [--root DIR]` exports `python-code-analyzer`, installs it
into a throwaway project, runs the real CLI headless and passes only if the tool loaded the Skill, ran its script and
reported the planted defects. Evidence: `docs/evidence/e2e-*.json`. Claude Code and Codex passed; Cursor is not
installed here (not tested).

## Not tested

- PowerShell install commands (bash commands are tested).
- Multi-user isolation (no user accounts exist).
- CI on GitHub Actions (workflow exists; results not reviewed in this phase).
