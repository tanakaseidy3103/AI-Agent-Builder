# Release check — 2026-12-12

## Decision: NO-GO

The application and extension tests/builds pass, and the extension package was
generated. Do not present this repository as release-ready yet: the worktree is
not clean, the database migration check could not connect, reference seeding and
external Claude Code E2E were not run, and four untracked audit logs contain
absolute home-path patterns. The Microsoft competition folder also lacks a
finished PowerPoint, Word report, and PDF.

| Gate | Result | Evidence |
|---|---|---|
| Clean worktree | FAIL | A dedicated readiness-branch commit records the reviewed files, but untracked quality-audit, competition, and research work remains in the workspace. It was not staged. |
| Backend tests | PASS | `Set-Location apps\api; .\.venv\Scripts\python.exe -m pytest -q -rs` → 459 passed, 1 skipped, 1 warning. The only skip was the Windows symlink-privilege test in `test_nas_harness.py`; sandbox tests were not skipped. |
| Web, extension, contracts, build | PASS | `npm.cmd test` → 100 web, 10 VS Code, and 1 contracts test passed. `npm.cmd run build` passed TypeScript and production builds; Vite reported a `use no memo` module-directive warning. |
| VS Code extension package | PASS | `npm.cmd run package --workspace apps/vscode` → VSIX packaged successfully (9 files, 16.07 KB). |
| Python SDK | PASS | `Set-Location packages\sdk-python; $env:PYTHONPATH='.'; ..\..\apps\api\.venv\Scripts\python.exe -m pytest -q tests` → 6 passed. |
| Database migrations | FAIL / BLOCKED | `Set-Location apps\api; .\.venv\Scripts\python.exe -m alembic check` timed out connecting to PostgreSQL; schema drift could not be checked. |
| Reference Skills | NOT RUN | `POST /studio/reference/seed` was not called because it mutates persistent data and was not approved. |
| External Claude Code E2E | NOT RUN | Not run; this uses the user's Claude Code subscription and requires explicit approval. |
| Secrets and evidence privacy | FAIL | No tracked credential files were found; `.env.example` and `.env.demo.example` are templates. History pattern matches were reviewed as test/validation fixtures. A scan of untracked evidence found absolute home-path patterns in `ext-policy-probe.log`, `npm-test-baseline.log`, `pytest-baseline.log`, and `vsix-package.txt`; those files were preserved and not redacted. |
| Documentation | PARTIAL | Japanese and English READMEs now record the 10 current extension unit tests; the historical 11-test row is retained with a separate current result. The 13-step VS Code 1.150 integration run is historical evidence and was not rerun in this check. Microsoft 365 Copilot account-specific evidence and final presentation deliverables are not confirmed. |

## Other checks and limitations

- The extension integration log records 13 passing checks on VS Code 1.150;
  it is a separate historical run from the 10 passing extension unit tests.
- No standalone lint script is defined in the root or web package scripts.
- Browser/responsive Playwright tests were not rerun in this readiness check.
- GitHub Copilot and Microsoft 365 Copilot claims must remain limited to genuine
  records; no account-specific Microsoft 365 Copilot use is asserted here.
- No files were deleted, archived, or pushed. Only the reviewed readiness
  milestone was committed; existing stashes and other untracked work were preserved.

Re-run the blocked/omitted gates after the PostgreSQL service is available,
the evidence logs are approved for redaction, and the required external-test
consent is provided. Update this check with the actual outcomes before changing
the decision to GO.
