# Roadmap

AI Agent Builder is free, local-first and community-driven: no paid plans, no subscriptions, no feature gates, no
telemetry, no mandatory paid AI provider. This roadmap is a statement of intent, not a promise of dates.
Status words follow the code: **done** means implemented and tested ([docs/TESTING.md](docs/TESTING.md)).

## Done

- Skill generation from plain language, static validation, Docker sandbox, repair loop, objective status
  (`validation_failed` / `validated` / `verified`), immutable versions, explicit refine.
- Export for Claude Code, Codex, Cursor; install into a project after approving the exact file list.
- Public `/v1` API with API keys; Python SDK.
- Business workflows: visual editor, AI draft, four-layer validation, test runs with MOCKED labels, human approval,
  production runs, execution history, n8n import/export foundation.
- VS Code extension (tested in VS Code; Cursor not yet tested).
- Model servers: Ollama (default) and any OpenAI-compatible server, local or hosted with the user's own key.
- Public Demo Mode (separate hardened process); CI with backend, web, SDK, extension and browser E2E jobs.

## Next (help welcome)

1. **Licence** chosen by the owner and added (recommendation in [docs/OPEN_SOURCE_READINESS.md](docs/OPEN_SOURCE_READINESS.md)).
2. **Accounts and authorization** for a shared, self-hosted team instance (today the Studio is single-user, local-only).
3. **Measured generation quality** with real local models, published with the method ([docs/benchmarks](docs/benchmarks)).
4. **Cursor** test of the extension and the export adapter.
5. **n8n**: verify import/export against a running n8n; optional API integration with user-provided credentials.
6. Workflow runtime out of the API process (a worker), so restarts do not interrupt executions.

## Later

- Workflow loops / for-each with hard limits; webhook and schedule triggers (need authentication first).
- Email / chat notification channels with user-provided credentials stored outside definitions.
- More Skill runtimes than Python standard library (with an explicit dependency policy).
- Raspberry Pi edge client (separate phase, real hardware testing only).

## Not planned

- A hosted SaaS run by the project, paid tiers, usage-based billing or feature restrictions.
- Built-in telemetry or analytics.
- Running generated code outside the sandbox, or workflows that execute arbitrary code.
