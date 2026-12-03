## What and why

<!-- What changes, and the problem it solves. Link the issue if there is one. -->

## How it was tested

<!-- Commands you ran and their results. Tests that could not run: say so (skipped/BLOCKED), never "passed". -->

- [ ] Backend: `cd apps/api && uv run pytest -q` (Docker running)
- [ ] Frontend / extension: `npm test && npm run build`
- [ ] Browser tests, if the UI changed: `npx playwright test …` (which specs: …)

## Checklist

- [ ] No secrets, keys, tokens or personal data in code, tests, fixtures, logs or screenshots
- [ ] Mocked models/services are labelled as mocks
- [ ] Generated code still runs only in the Docker sandbox; workflows stay declarative
- [ ] Works without a paid service (Ollama or another self-hosted model server)
- [ ] No telemetry or new outbound network calls (or they are opt-in and documented)
- [ ] Documentation updated, including limitations
- [ ] Database change? Alembic migration added and `alembic upgrade head` + `alembic check` pass on PostgreSQL
