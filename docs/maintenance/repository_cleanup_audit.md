# Repository cleanup audit

## Decision

No file is approved for deletion. The repository scan found referenced product
screenshots and historical submission artifacts, plus untracked competition and
quality-audit work. Preserve all untracked files. Four older workflow screenshots
are archive candidates only; ask for explicit approval before moving or deleting
them. No cleanup was performed.

The inventory is limited to repository cleanup candidates: tracked screenshots
and image assets, hackathon deliverables, and untracked evidence/research items.
Exact paths, references, and recommendations are below. Paths are relative to
the repository root.

## Tracked assets and submission files

| Path | Type and purpose | References / evidence | Decision |
|---|---|---|---|
| `docs/screenshots/overview.png` | PNG; product overview | `README.md`, `README.en.md` | KEEP |
| `docs/screenshots/agent-studio-real-run.png` | PNG; Agent Studio example | `README.md`, `README.en.md` | KEEP |
| `docs/screenshots/code-workspace.png` | PNG; code workspace | `README.md`, `README.en.md` | KEEP |
| `docs/screenshots/skill-flow.png` | PNG; Skill Flow example | `README.md`, `README.en.md` | KEEP |
| `docs/screenshots/validation-report.png` | PNG; validation view | `README.md`, `README.en.md` | KEEP |
| `docs/screenshots/evaluations.png` | PNG; evaluation view | `README.md`, `README.en.md` | KEEP |
| `docs/screenshots/export.png` | PNG; export view | `README.md`, `README.en.md` | KEEP |
| `docs/screenshots/my-agents.png` | PNG; agents view | `README.md`, `README.en.md` | KEEP |
| `docs/screenshots/mobile-overview.png` | PNG; mobile overview | `README.md`, `README.en.md` | KEEP |
| `docs/evidence/screenshots/before/2026-11-06-first-workspace-result.png` | PNG; before redesign | `docs/ui-comparison.md` | KEEP |
| `docs/evidence/screenshots/before/2026-11-06-first-workspace-start.png` | PNG; before redesign | `docs/ui-comparison.md` | KEEP |
| `docs/evidence/screenshots/before/2026-11-06-robot-cards-ui.png` | PNG; before redesign | `docs/ui-comparison.md` | KEEP |
| `docs/evidence/screenshots/final-overview.png` | PNG; after redesign | `docs/ui-comparison.md` | KEEP |
| `docs/evidence/screenshots/final-studio-start.png` | PNG; after redesign | `docs/ui-comparison.md` | KEEP |
| `docs/evidence/screenshots/final-studio-run-validated.png` | PNG; validated after-redesign run | `docs/ui-comparison.md` | KEEP |
| `docs/evidence/screenshots/real-generation-outcome-llama.png` | PNG; real Ollama generation evidence | `docs/TESTING.md` | KEEP |
| `docs/evidence/screenshots/workflow-1-easy-todo.png` | PNG; historical workflow evidence | No external reference identified | ARCHIVE candidate; approval required |
| `docs/evidence/screenshots/workflow-2-medium-python.png` | PNG; historical workflow evidence | No external reference identified | ARCHIVE candidate; approval required |
| `docs/evidence/screenshots/workflow-3-hard-laravel.png` | PNG; historical workflow evidence | No external reference identified | ARCHIVE candidate; approval required |
| `docs/evidence/screenshots/workflow-4-refined-laravel.png` | PNG; historical workflow evidence | No external reference identified | ARCHIVE candidate; approval required |
| `apps/vscode/media/icon.svg` | SVG; extension package icon | Referenced as the VS Code extension media asset | KEEP |
| `hackathons/ugreen-2026/submission/project-proposal.html` | HTML; submitted hackathon proposal | UGREEN submission directory | KEEP |
| `hackathons/ugreen-2026/submission/project-proposal.pdf` | PDF; submitted hackathon proposal | UGREEN submission directory | KEEP |
| `hackathons/ugreen-2026/submission/nas-project-memory.zip` | ZIP; packaged hackathon submission | Submission directory and `zip-validation.json` | KEEP; archive only after verifying a replacement |

## Untracked research, competition, and quality-audit files

These are present in the working tree but not tracked by Git. Their history and
external references cannot be inferred safely. Treat them as user work; preserve
them unless the user approves a specific change.

| Path | Type and purpose | References / evidence | Decision |
|---|---|---|---|
| `docs/competition/microsoft/ecosystem-assessment.md` | Markdown; Microsoft ecosystem research | Untracked; no checked-in reference identified | KEEP; approval required for cleanup |
| `docs/competition/microsoft/slides.md` | Markdown; presentation draft | Untracked; no checked-in reference identified | KEEP; approval required for cleanup |
| `docs/competition/microsoft/copilot-evidence/README.md` | Markdown; evidence index | Untracked; no checked-in reference identified | KEEP; approval required for cleanup |
| `docs/competition/microsoft/copilot-evidence/development-decisions/2026-12-12-part-8.md` | Markdown; engineering decisions | Untracked; no checked-in reference identified | KEEP; approval required for cleanup |
| `docs/competition/microsoft/copilot-evidence/github-copilot/2026-12-12-session.md` | Markdown; GitHub Copilot session record | Untracked; no checked-in reference identified | KEEP; approval required for cleanup |
| `docs/competition/microsoft/copilot-evidence/microsoft-365-copilot/workflows.md` | Markdown; Microsoft 365 Copilot workflow record | Untracked; no checked-in reference identified | KEEP; verify claims against actual use |
| `docs/competition/microsoft/copilot-evidence/validation/2026-12-12-research-verification.md` | Markdown; research validation | Untracked; no checked-in reference identified | KEEP; approval required for cleanup |
| `docs/competition/microsoft/copilot-evidence/validation/phase-3-results.md` | Markdown; Phase 3 validation record | Untracked; no checked-in reference identified | KEEP; approval required for cleanup |
| `docs/competition/microsoft/copilot-evidence/validation/test-results.csv` | CSV; test evidence, including historical test runs | Untracked; no checked-in reference identified | KEEP; distinguish historical results from current reruns |
| `docs/research/COMPETITIVE_MATRIX.md` | Markdown; competitive research | Untracked; no checked-in reference identified | KEEP; approval required for cleanup |
| `apps/web/e2e/quality-audit.spec.ts` | TypeScript; quality-audit browser test | Untracked; test source in working tree | KEEP; do not remove without review |
| `docs/quality-audit/screenshots/01-empty-agents.png` | PNG; empty-state audit | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/01-empty-evaluations.png` | PNG; empty-state audit | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/01-empty-executions.png` | PNG; empty-state audit | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/01-empty-integrations.png` | PNG; empty-state audit | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/01-empty-overview.png` | PNG; empty-state audit | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/01-empty-settings.png` | PNG; empty-state audit | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/01-empty-studio.png` | PNG; empty-state audit | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/01-empty-workflows.png` | PNG; empty-state audit | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/02-generation-error-ROUTE-MOCKED.png` | PNG; mocked generation error | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/02-loading-agents-ROUTE-MOCKED.png` | PNG; mocked loading state | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/02-workflows-api-error-ROUTE-MOCKED.png` | PNG; mocked workflow API error | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/02-workflows-api-error-while-retrying-ROUTE-MOCKED.png` | PNG; mocked workflow retry/error | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/03-generated-skill-details.png` | PNG; generated Skill details | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/03-generation-in-progress.png` | PNG; generation progress state | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/03-generation-success.png` | PNG; generation success state | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/03-skill-configuration-plan-review.png` | PNG; Skill plan review | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/03-skill-export.png` | PNG; Skill export state | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/03-skill-validation.png` | PNG; Skill validation state | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/03-studio-initial.png` | PNG; initial Studio state | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/03-validation-results.png` | PNG; validation results | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/04-export-warning-code-runs-outside-sandbox.png` | PNG; export safety warning | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/04-workflow-security-validation-failures.png` | PNG; workflow security validation | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/05-execution-history-detail.png` | PNG; execution-history detail | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/05-workflow-ai-draft.png` | PNG; workflow AI draft | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/05-workflow-editor-reloaded-long-name.png` | PNG; workflow editor long-name case | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/05-workflow-list-long-name.png` | PNG; workflow list long-name case | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/05-workflow-test-execution.png` | PNG; workflow test execution | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1024x768-code-detail.png` | PNG; responsive code-detail view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1024x768-overview.png` | PNG; responsive overview | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1024x768-studio.png` | PNG; responsive Studio view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1024x768-workflows-detail.png` | PNG; responsive workflow detail | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1366x768-code-detail.png` | PNG; responsive code-detail view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1366x768-overview.png` | PNG; responsive overview | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1366x768-studio.png` | PNG; responsive Studio view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1366x768-workflows-detail.png` | PNG; responsive workflow detail | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1440x900-code-detail.png` | PNG; responsive code-detail view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1440x900-overview.png` | PNG; responsive overview | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1440x900-studio.png` | PNG; responsive Studio view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1440x900-workflows-detail.png` | PNG; responsive workflow detail | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1920x1080-code-detail.png` | PNG; responsive code-detail view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1920x1080-overview.png` | PNG; responsive overview | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1920x1080-studio.png` | PNG; responsive Studio view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-1920x1080-workflows-detail.png` | PNG; responsive workflow detail | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-390x844-code-detail.png` | PNG; mobile code-detail view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-390x844-overview.png` | PNG; mobile overview | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-390x844-studio.png` | PNG; mobile Studio view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-390x844-workflows-detail.png` | PNG; mobile workflow detail | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-768x1024-code-detail.png` | PNG; tablet code-detail view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-768x1024-overview.png` | PNG; tablet overview | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-768x1024-studio.png` | PNG; tablet Studio view | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/06-768x1024-workflows-detail.png` | PNG; tablet workflow detail | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/07-keyboard-focus-overview.png` | PNG; keyboard-focus accessibility check | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/07-keyboard-focus-studio.png` | PNG; keyboard-focus accessibility check | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/07-keyboard-focus-workflows.png` | PNG; keyboard-focus accessibility check | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/screenshots/08-dark-scheme-requested.png` | PNG; requested dark color scheme | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/build-baseline.log` | LOG; build baseline | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/context-probes.log` | LOG; context-probe output | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/ext-policy-probe.log` | LOG; extension policy probe | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/npm-test-baseline.log` | LOG; test baseline | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/pw-demo.log` | LOG; Playwright demo results | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/pw-full.log` | LOG; Playwright full-suite results | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/pw-quality-audit.log` | LOG; Playwright quality-audit results | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/pytest-baseline.log` | LOG; backend test baseline | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/visual-metrics.json` | JSON; visual audit metrics | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/vscode-integration.log` | LOG; VS Code integration results | Untracked; no checked-in reference identified | KEEP; approval required |
| `docs/quality-audit/test-results/vsix-package.txt` | TXT; VSIX packaging result | Untracked; no checked-in reference identified | KEEP; approval required |

## Microsoft presentation readiness notes

- The Microsoft directory currently contains Markdown and CSV content, not a
  finished PowerPoint, Word report, or PDF. Those deliverables remain outstanding.
- The records distinguish GitHub Copilot from Microsoft 365 Copilot. Do not
  treat workflow descriptions or generated documentation as proof of actual
  Microsoft 365 Copilot use; add only genuine prompts, outputs, and screenshots.
- The competition evidence CSV contains an earlier VS Code unit-test result of
  11 passing tests. A later rerun on this workspace produced 10 passing tests.
  Preserve the historical row and append the new run instead of rewriting history.
- The existing UI comparison screenshots are referenced documentation evidence;
  the quality-audit screenshots and logs are untracked and must be preserved.
- A local path scan found absolute home-path patterns in these untracked logs:
  `docs/quality-audit/test-results/ext-policy-probe.log`,
  `docs/quality-audit/test-results/npm-test-baseline.log`,
  `docs/quality-audit/test-results/pytest-baseline.log`, and
  `docs/quality-audit/test-results/vsix-package.txt`. Do not distribute those
  copies unredacted. They were left unchanged pending explicit approval.

## Cleanup outcome

No files were deleted, moved, or archived. There are no confirmed safe deletion
candidates. The four `workflow-*.png` files are the only archive candidates
identified, and require explicit user approval before action.
