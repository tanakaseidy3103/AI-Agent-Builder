# AI Agent Builder for VS Code and Cursor

A thin client of your **local** AI Agent Builder API. Nothing is generated, validated or executed inside the editor:
the backend does it (Skill pipeline, Docker sandbox, validators, workflow runtime). The extension refuses any
`aiAgentBuilder.apiUrl` that is not on this machine, because the Studio API only serves loopback clients.

## What it does

| Command (palette: "AI Agent Builder: …") | What happens |
|---|---|
| Generate a Skill from a description | Starts a generation (selected text can be the description) and follows it to `verified` / `validated` / `validation_failed` |
| Open Skill files | Opens SKILL.md, the scripts, tests and manifest read-only from the API |
| Validate Skill (sandbox) | Re-runs static checks, unit tests and eval cases in the Docker sandbox |
| Install Skill into this workspace… | Shows the **exact list of files** and the git branch, then writes only after you click *Approve*. Never overwrites; the undo command is printed in the output channel |
| Analyze this workspace | Languages, frameworks and git state of the open folder (read-only) |
| Test-run a workflow | Runs a workflow in test mode with a JSON input and prints node-level results (MOCKED nodes are labelled) |
| Open in Web Studio | Opens the workflow in the browser editor |

The **AI Agent Builder** view in the activity bar lists Skills (with version and status) and Workflows.

## Install

```bash
npm run package -w apps/vscode            # -> apps/vscode/ai-agent-builder.vsix
code --install-extension apps/vscode/ai-agent-builder.vsix
cursor --install-extension apps/vscode/ai-agent-builder.vsix   # Cursor: same file (Extensions view > … > Install from VSIX)
```

Start the API first (`cd apps/api && python -m uvicorn app.main:app`), and Docker for sandbox runs.

## Tests

| Suite | Command | What it proves |
|---|---|---|
| Unit (client) | `npm test -w apps/vscode` | HTTP client against a real local HTTP server: local-only URL rule, error messages, raw file text, polling limits, plan/execution texts. Runs in CI |
| Integration (real VS Code) | `VSCODE_PATH=<Code.exe> npm run test:vscode -w apps/vscode` | Launches VS Code with the extension in an **isolated profile** against the mocked-LLM API (`apps/api/scripts/e2e_mock_server.py`, Docker running) and runs 13 steps, including project-context preview/consent, ignored and out-of-workspace rejection, context non-persistence, install approval, generation, and workflow testing. The only stand-in is the user's click on dialogs |

Compatibility: built against `@types/vscode` **1.90** (`engines.vscode ^1.90.0`) so it uses no API newer than that,
because Cursor ships an older VS Code base. **Tested in VS Code 1.150. Not yet tested in Cursor** (not installed on the
development machine). Manual Cursor check: install the .vsix, open a Python folder, run *Check connection*, *Analyze
this workspace*, *Install Skill…* (approve and refuse) and *Test-run a workflow*, and compare with the table above.
