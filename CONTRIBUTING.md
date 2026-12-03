# Contributing to AI Agent Builder

Thank you for helping. AI Agent Builder is a free, local-first project: no paid plans, no feature gates, no
telemetry. Contributions that keep it that way are welcome.

> **Licence status:** the repository owner has not chosen a licence yet (see
> [docs/OPEN_SOURCE_READINESS.md](docs/OPEN_SOURCE_READINESS.md)). Until a `LICENSE` file exists, please open issues and
> discussions, but hold larger pull requests: contributions will be accepted under the licence the owner adopts.

## Ways to help

- Report a bug or a confusing message ([bug report](.github/ISSUE_TEMPLATE/bug_report.yml)).
- Propose a feature ([feature request](.github/ISSUE_TEMPLATE/feature_request.yml)); check the [roadmap](ROADMAP.md) first.
- Improve documentation, translations (English / Japanese UI), or tests.
- Try the project on another OS, GPU or model server and report what happened.
- Report security problems **privately**: see [SECURITY.md](SECURITY.md), never in a public issue.

## Set up

Follow [docs/INSTALL.md](docs/INSTALL.md). You need Node 22+, uv, Docker and (for real generation) Ollama or any
OpenAI-compatible server. No paid service is required.

## Before you open a pull request

Run what your change touches (full commands in [docs/TESTING.md](docs/TESTING.md)):

```bash
cd apps/api && uv run pytest -q          # backend; Docker running for the sandbox tests
npm test && npm run build                # web, VS Code extension, contracts (from the repository root)
cd apps/web && npx playwright test       # browser tests; needs the API (see TESTING.md for the mocked-LLM server)
```

and fill in the [pull request template](.github/pull_request_template.md).

## Project rules (they are what makes the project trustworthy)

1. **Never fake a result.** A test that cannot run is reported as skipped or BLOCKED, not passed. No invented
   benchmarks, screenshots or metrics.
2. **Label mocks.** Mocked models, services or responses are named as such in code, tests and UI (`MOCKED`,
   `fake:scripted (MOCKED LLM)`).
3. **Generated code never runs on the host.** It runs in the Docker sandbox. Workflows stay declarative.
4. **No secrets** in code, tests, fixtures, logs, exports or screenshots. Use `.env` (ignored by git).
5. **No telemetry.** The app must not send data anywhere except the model server and the services the user
   configured (allowlisted workflow hosts).
6. **Local-first.** A feature must work with Ollama or another self-hosted model server; a paid provider can be an
   option, never a requirement.
7. Keep changes small and explain *why* in the commit message. Commit style used so far:
   `feat(scope): …`, `fix(scope): …`, `test(e2e): …`, `docs: …`.
8. Update the documentation that describes what you changed, including limitations.

## Where things are

See [docs/architecture.md](docs/architecture.md) and the repository layout in the [README](README.md#repository-structure).

## Conduct

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).
