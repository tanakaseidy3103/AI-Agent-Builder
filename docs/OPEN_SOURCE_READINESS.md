# Open-source readiness

Audit date: 2026-12-03, branch `feature/workflow-automation`. Facts below come from the lockfiles, the installed
packages, `git grep` over tracked files and `git log -p` over the whole history.

## 1. Licence assessment (decision pending: the owner chooses; no LICENSE file is added until then)

Today the repository has **no licence**, so by default all rights are reserved: nobody may legally use, modify or
redistribute it, and contributions have no defined terms. `apps/vscode/package.json` says `"UNLICENSED"`.

| | MIT | Apache License 2.0 |
|---|---|---|
| What users may do | use, modify, redistribute, sell, including in closed products | the same |
| Conditions | keep the copyright notice and licence text | keep notices and licence text, keep a `NOTICE` file if there is one, mark modified files |
| Patents | no explicit patent grant | **explicit patent licence** from every contributor, and it terminates for anyone who sues over a patent in the work |
| Contributions | inbound = outbound by convention only | **section 5**: contributions are under Apache 2.0 unless stated otherwise (no CLA needed) |
| Trademarks | not mentioned | explicitly **not** granted (protects the project name) |
| Length / familiarity | ~170 words, universal in the JavaScript world | longer; standard for foundation and enterprise projects |
| Compatibility | compatible with almost everything | compatible with GPLv3, **not** with GPL**v2**-only code (none is used here) |

**Recommendation: Apache License 2.0.** The goal is adoption by developers *and companies* in AI tooling, where
patents are active. Apache 2.0's explicit patent grant and retaliation clause, its built-in contribution terms (no
CLA bureaucracy for a volunteer project) and its trademark clause make it easier for a company's legal review to
approve, while staying just as free as MIT for users. MIT remains a good choice if maximum brevity matters more.

After the decision: add `LICENSE` (and, for Apache, a short `NOTICE`), set the `license` field in every
`package.json`/`pyproject.toml`, replace the README "Contributing and license" paragraph, and remove the licence note
in CONTRIBUTING.md. Decide separately how to licence `hackathons/ugreen-2026/` (it was submitted to a contest
whose terms may apply, and it names a third-party brand) and the screenshots in `docs/`.

## 2. Dependencies and licences

| Group | Result |
|---|---|
| Python runtime (36 packages installed from `uv.lock`) | MIT, BSD, Apache-2.0, PSF: permissive. **psycopg / psycopg-binary: LGPL-3.0** (used unmodified as a library: fine; the production Docker image redistributes it, so include its licence text and allow replacing it). **certifi: MPL-2.0** (unmodified: fine). `opentelemetry-api` is a dependency of FastAPI itself; only the no-op API is installed (no SDK, no exporter): it sends nothing. |
| Web runtime (shipped in the browser bundle) | React, React DOM, TanStack Query, React Flow (`@xyflow/react`) and its dependencies (zustand, classcat, d3-*): MIT / ISC. React Flow's attribution link is now shown on the canvas (it was hidden). |
| npm dev tooling (not shipped) | mostly MIT/ISC/Apache/BSD. Notable: lightningcss MPL-2.0 (build tool), `@vscode/vsce` dependencies under Artistic-2.0, jszip MIT-or-GPL-3.0 (choose MIT), `@vscode/vsce-sign` under Microsoft's own licence (packaging only). None of these end up in the app or the `.vsix`. 2 moderate advisories (minimatch via `@vscode/vsce`) affect only local packaging. |
| Assets | No external fonts, CDNs or images are loaded; the favicon is inline; icons are hand-made SVG; screenshots are of this app. |

A `THIRD_PARTY_NOTICES` file can be generated from the lockfiles once the licence is chosen.

## 3. Secrets, credentials and personal data

| Check | Result |
|---|---|
| Secret patterns (API keys, tokens, private keys, `aab_` keys) in tracked files | only a **test fixture** (a private-key *header* used to test the secret detector) |
| Same patterns across **all git history** | the same single fixture commit; nothing else |
| `.env` / key files ever committed | never; only `.env.example` and `apps/api/.env.demo.example` (placeholders) |
| Personal paths (`C:\Users\<name>`), the author's e-mail address | not present in tracked files; commits use a GitHub `noreply` address |
| Untracked personal material | `docs/job-project-planning/` and `.claude/settings.json` are untracked: keep them out of commits (consider `.gitignore`) |

## 4. Privacy and telemetry

No analytics, tracking or error-reporting service in the backend, the web app or the extension (searched for
Sentry, PostHog, Google Analytics, Mixpanel, Segment, Amplitude, Plausible, OpenTelemetry exporters). Outbound
connections are only those the user configures: the model server, allowlisted workflow HTTP hosts, Docker.
With a hosted OpenAI-compatible provider, prompts, Skill code and AI-step data go to that provider (documented in
[INSTALL.md](INSTALL.md#5-choose-the-model-server)).

## 5. Local-first: what works without paying anyone

| Capability | Works locally | Evidence |
|---|---|---|
| Run the app (API, Web Studio, PostgreSQL, sandbox) | yes | clean install from scratch, [INSTALL.md](INSTALL.md#verified-clean-installation-2026-12-03) |
| Ollama | yes (default) | `/health/ready` and `/studio/models` against Ollama 0.40.19 |
| External providers with the user's own key | yes, any OpenAI-compatible server (**new**: `LLM_PROVIDER=openai_compatible`) | 5 tests against a real local OpenAI-compatible HTTP server; key never logged or returned. **Not tested against a hosted paid provider** (no paid calls were made). |
| Create Skills | yes | pipeline tests (generation with a real model not re-run here: owner's rule for this laptop) |
| Build, validate and execute workflows | yes | workflow lifecycle on the clean install and on the existing database |
| VS Code extension | yes | installed from `.vsix` in VS Code; client checked against the real API |

## 6. Community files

Added: [CONTRIBUTING.md](../CONTRIBUTING.md), [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) (Contributor Covenant 2.1 by
reference), [SECURITY.md](../SECURITY.md) (private reporting), issue forms and a pull-request template under
`.github/`, [ROADMAP.md](../ROADMAP.md), [INSTALL.md](INSTALL.md), [SELF_HOSTING.md](SELF_HOSTING.md).

## 7. Owner actions before announcing the project

1. Choose the licence (above) and add it.
2. Enable **Private vulnerability reporting** (Settings → Code security) so the SECURITY.md link works.
3. Decide the licence/status of `hackathons/ugreen-2026/` and the screenshots.
4. Make a stable default branch (today the default is `feature/phase1-compiler-reliability`) and merge the current work.
5. Add a contact for Code of Conduct reports if the GitHub profile has none.
