# Self-hosting for individuals and teams

AI Agent Builder has **no central service**: nobody runs it for you and nothing is sent to the authors. Everyone who
wants it hosts their own copy. This page explains the safe ways to do that and the one way you must not.

## The rule

The Studio API (`app.main`: `/studio/*`, `/v1/*`) is **single-user and has no login**. It trusts requests from the
same machine (loopback) and refuses others (`STUDIO_LOCAL_ONLY=true`, Host allowlist, cross-site checks). It can run
code in Docker, write files into folders you point it at, and send data to your model server.

**Never publish the Studio API or the Web Studio on a network or the internet, and never set
`STUDIO_LOCAL_ONLY=false` on a shared network.** Anyone who can reach it controls it. Multi-user accounts and
authentication are on the [roadmap](../ROADMAP.md); until they exist, the options below are the supported ones.

## Option A: on your own computer (recommended)

Follow [INSTALL.md](INSTALL.md). Everything binds to `127.0.0.1`. This is the normal way to use the project.

## Option B: on your own server or VM, used only by you

Run the same installation on a Linux VM you control (cloud or homelab) and **reach it through an SSH tunnel**, so
the API still only ever sees loopback clients:

```bash
ssh -N -L 8000:127.0.0.1:8000 -L 5173:127.0.0.1:5173 you@your-server
# then open http://localhost:5173 on your laptop; the VS Code extension uses http://127.0.0.1:8000 as usual
```

- Do not open ports 8000, 5173, 5432/5433 or 11434 in the firewall. SSH (key-only login) is the only entry point.
- A private network (WireGuard, Tailscale) instead of SSH is equivalent only if you also put an authenticating
  reverse proxy in front; the API itself would see non-loopback clients and refuse them, which is the intended
  behaviour.
- A remote GPU box for the model: keep Ollama private and use the authenticating proxy in
  [`deploy/ollama-proxy.Caddyfile.example`](../deploy/ollama-proxy.Caddyfile.example) with `OLLAMA_API_KEY`, or use an
  OpenAI-compatible server that requires a key (`LLM_PROVIDER=openai_compatible`).

## Option C: a public demo for visitors

The repository includes a separate, hardened **Demo Mode** process (`app.demo.app`, `/demo/*`): anonymous sessions,
per-visitor isolation, quotas, its own database and storage, and none of the Studio routes. Hosting it publicly is
documented step by step in [DEPLOY.md](DEPLOY.md) and [DEMO.md](DEMO.md). It is a showcase, not a team workspace:
visitors cannot install into folders, use workflows or manage API keys.

## Option D: a shared team instance

**Not supported yet.** It needs user accounts, per-user data isolation and authorization, which do not exist. Please
do not work around this with a shared password in a reverse proxy: every user would have full control of the host's
Docker and of every other user's Skills and workflows. Follow or contribute to the roadmap item instead.

## Operating your instance

- Back up PostgreSQL (`pg_dump -Fc`) and the `STORAGE_DIR` folder (Skill packages); see [DEPLOY.md](DEPLOY.md#database-backups).
- Run `alembic upgrade head` after every update (back up first).
- Health: `GET /health` and `GET /health/ready`. Logs are uvicorn's standard output; nothing is sent elsewhere.
- No telemetry is built in. If you add monitoring, it is yours.
