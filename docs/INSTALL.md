# Installation (from scratch, everything local, no paid service)

Verified on 2026-12-03 with a fresh copy of the repository, a new database and new dependencies on Windows 11
(results at the end). The same steps apply to macOS and Linux (`.venv/bin/python` instead of `.venv\Scripts\python.exe`).

## 1. Requirements

| Tool | Why | Version |
|---|---|---|
| Git | get the code | any |
| Node.js + npm | web Studio, VS Code extension | 22+ |
| [uv](https://docs.astral.sh/uv/) | Python 3.12 and the locked backend dependencies | recent |
| Docker (Desktop or Engine) | PostgreSQL and the sandbox that runs generated code | recent |
| A model server | generates Skills and workflow drafts | [Ollama](https://ollama.com) 0.40+ (default), **or** any OpenAI-compatible server (see §5) |

Hardware: 16 GB RAM recommended for a 7B model; a GPU makes generation much faster (CPU works, minutes per Skill).
Everything except generation (workflows, validation, sandbox runs, the extension) works without a GPU.

## 2. Get the code and dependencies

```bash
git clone https://github.com/tanakaseidy3103/AI-Agent-Builder.git
cd AI-Agent-Builder
npm ci                                   # web, VS Code extension, contracts (exact versions from package-lock.json)
cd apps/api && uv sync --frozen && cd ../..   # backend (exact versions from uv.lock)
docker pull python:3.12-slim             # the sandbox image
ollama pull qwen2.5-coder                # about 4.7 GB; skip if you use another model server
```

## 3. Configure

```bash
cp .env.example apps/api/.env            # never commit it (it is in .gitignore)
```

Change at least `POSTGRES_PASSWORD` (and the same password inside `DATABASE_URL`). All variables:
[README → Environment configuration](../README.md#environment-configuration).

## 4. Start

```bash
docker compose up -d db                  # PostgreSQL on 127.0.0.1:5433 (only reachable from this machine)
cd apps/api
uv run alembic upgrade head              # creates or upgrades the schema; safe to run again
uv run uvicorn app.main:app --port 8000  # the API, on the host (it starts sandbox containers with your docker CLI)
```

In another terminal:

```bash
npm run dev -w apps/web                  # Web Studio on http://localhost:5173
curl http://127.0.0.1:8000/health/ready  # {"status":"ready","checks":{"database":true,"sandbox":true,"model":true}}
curl -X POST http://127.0.0.1:8000/studio/reference/seed   # optional: five human-written example Skills
```

## 5. Choose the model server

**Ollama (default, nothing to configure):** `OLLAMA_BASE_URL=http://localhost:11434`, `LLM_MODEL=qwen2.5-coder:latest`.

**Any OpenAI-compatible server** (local LM Studio, llama.cpp server, vLLM, or a hosted provider with your own key):

```env
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=http://localhost:1234/v1      # LM Studio; llama.cpp: http://localhost:8080/v1; hosted: the provider's /v1 URL
LLM_MODEL=<a model id from GET $LLM_BASE_URL/models>
LLM_API_KEY=                               # only if the server needs one; put it ONLY in apps/api/.env
```

The key is sent only to `LLM_BASE_URL`, never logged, never returned by the API and never shown in the UI.
**Privacy:** with a hosted provider, your prompts, the Skill code and workflow data sent to AI steps leave your
machine and follow that provider's terms. With Ollama or another local server nothing leaves the machine.

## 6. VS Code / Cursor extension (optional)

```bash
npm run package -w apps/vscode           # -> apps/vscode/ai-agent-builder.vsix
code --install-extension apps/vscode/ai-agent-builder.vsix
```

It talks to `http://127.0.0.1:8000` (setting `aiAgentBuilder.apiUrl`; only local addresses are accepted). Run
*Developer: Reload Window*, then *AI Agent Builder: Check connection to the local API*. Details: [apps/vscode/README.md](../apps/vscode/README.md).

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `python.exe … blocked by an Application Control policy` (Windows) | **Smart App Control** blocks the virtualenv's `python.exe`. Run the uv-managed base interpreter with the environment's packages: `$env:PYTHONPATH = "<repo>\apps\api\.venv\Lib\site-packages;."` then `& "$env:APPDATA\uv\python\cpython-3.12-windows-x86_64-none\python.exe" -m uvicorn app.main:app --port 8000` (same for `-m alembic`, `-m pytest`). For the browser tests set `AAB_PYTHON` to that interpreter (see [TESTING.md](TESTING.md)). |
| `uv sync`: `failed to hardlink … (os error 396)` | the uv cache and the project are on different or cloud-synced drives (e.g. OneDrive). Use `uv sync --frozen --link-mode=copy`. Moving the repository out of OneDrive avoids several such issues ([MOVE_OUT_OF_ONEDRIVE.md](MOVE_OUT_OF_ONEDRIVE.md)). |
| `port is already allocated` for 5433 | another PostgreSQL uses it. Create `docker-compose.override.yml` with `services: { db: { ports: !override ["127.0.0.1:5434:5432"] } }` and use port 5434 in `DATABASE_URL`. |
| `/health/ready`: `"sandbox": false` | Docker is not running, or `python:3.12-slim` was not pulled. Nothing can become `verified` without it. |
| `/health/ready`: `"model": false` | the model server is not reachable at `OLLAMA_BASE_URL` / `LLM_BASE_URL`, or the key was refused. |
| a generation fails with a database error about `target_skill_id` or workflow routes return 500 | the schema is old: run `alembic upgrade head` (back up first: `docker exec <db container> pg_dump -U aab -d aab -Fc > backup.dump`). |
| The extension says "API not reachable" | the API is not running on `aiAgentBuilder.apiUrl`, or the URL is not local. |

## Verified clean installation (2026-12-03)

Fresh clone plus the current changes, empty PostgreSQL 17, Windows 11, Docker 29.9.2, Ollama 0.40.19:
`npm ci` OK; `uv sync --frozen` needed `--link-mode=copy` (cloud-synced cache, see above) and the Smart App
Control workaround; `.env` created from `.env.example`; `alembic upgrade head` to 0005 and `alembic check` clean;
`/health/ready` ready; five reference Skills **verified** in the sandbox; a workflow with a Skill node created, test-run,
refused in production before approval (409), approved and run in production; backend tests **459 passed**, 1 skipped;
web 100, extension 5, contracts 1 passed; production build and `.vsix` packaging OK.
