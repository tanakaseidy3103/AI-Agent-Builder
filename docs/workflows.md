# Business workflows

A workflow is a **structured definition** (nodes + connections) that the Studio validates deterministically and a
runtime executes. The model can propose a workflow from plain language, but it never decides whether it is valid
or what a run produced. Code never runs here: anything that needs code is a Skill, and Skills run in the Docker sandbox.

Status: **implemented and tested** (backend, Web Studio editor, VS Code extension commands). See
[Not implemented](#not-implemented) for what is explicitly out.

## Concepts

| Term | Meaning |
|---|---|
| Workflow | A named automation. Has an ordered list of immutable versions. |
| Version | One saved definition (`workflow_versions`). Saving always creates the next version; nothing is overwritten. Stores its validation report, its source (`manual`, `ai`, `import`, `duplicate`) and, for AI versions, the request. |
| Approval | A person approves a version for **production** runs. Test runs do not need it. Only a version that is valid *now* and does not depend on MOCKED responses can be approved. |
| Execution | One run of one version: `test` or `run` (production). Status `queued → running → completed / failed / cancelled`. Every node result is stored. |

## Node types

| Type | Configuration | Output | Notes |
|---|---|---|---|
| `trigger` | `kind: "manual"`, optional `input_schema` | the run input | exactly one per workflow; webhook/schedule are **not implemented** (refused by validation) |
| `skill` | `skill` (slug), `version` (pin, recommended), `input` mapping | the Skill's output | through `app/skills/runner.py`, the same path as `/v1`: code Skills only `verified` and only in the Docker sandbox; instruction Skills `validated` and answered by the model |
| `ai` | `prompt`, optional `system` | `{text}` | one model call; **not** an autonomous agent |
| `transform` | `output` mapping | the mapping, resolved | builds data from references; no code |
| `condition` | `left`, `op`, `right` | `{result}` + branch | ops: `eq ne gt gte lt lte contains not_contains exists not_exists empty not_empty`; outgoing connections `true` / `false` |
| `http` | `method`, `url`, optional `body`, optional `mock_response` | `{status, body}` | **only hosts on `WORKFLOW_HTTP_ALLOWLIST`**; redirects never followed (a 3xx fails the node); response capped; `mock_response` is used by TEST runs only and reported as MOCKED; credentials in headers are refused |
| `database` | `operation` (`put get list delete`), `collection`, `key`, `value` | operation result | the workflow's own record store (`workflow_records`); test runs use a separate `test` namespace and never touch `live` data |
| `notify` | `recipient`, `message` | `{notification_id}` | **in-app** notification (Executions page); email/chat **not implemented** |
| `output` | `output` mapping | the workflow result | ends a path |

### References

Configuration values may contain `{{input.<path>}}` (the run input) and `{{nodes.<id>.output.<path>}}`,
`{{nodes.<id>.error}}`, `{{nodes.<id>.status}}` (an earlier node). Paths walk objects and list indexes
(`items.0.name`). They are resolved by a path parser in `app/workflows/refs.py`; there are no operators, calls or
expressions, so a reference cannot execute anything. A value that is exactly one reference keeps its type; references
inside longer text are rendered as text. A reference to a node that does not run earlier is a validation error.

### Connections

`{id, source, target, source_handle}`. `source_handle` is `null` (normal), `"true"` / `"false"` (only from a
condition) or `"error"` (taken only when the source node fails: error handling). A node runs when **at least one**
incoming connection is taken; otherwise it is recorded as `skipped`. A failed node without an `error` connection fails
the execution.

## Lifecycle

```
describe (AI) ─┐
import (n8n) ──┼─► draft in the editor ──► live validation (server) ──► save = new immutable version
build by hand ─┘                                                         │
                                         test run (sample input, mocks allowed) ◄─┤
                                         approve version (human) ──► production run (no mocks, allowlisted HTTP only)
execution: queued → running ──► node by node (topological order) ──► completed | failed | cancelled
```

1. **Before every run** the version is validated again against the current database (a Skill may have lost its
   `verified` status since the version was saved). Invalid → 409 with the report.
2. Nodes run one at a time in topological order. The graph is acyclic by validation, so **every run terminates**
   (this is how infinite loops are prevented; loops are not offered).
3. Limits: `WORKFLOW_TIMEOUT_S` for the whole run (checked before each node), each node's own limits (Skill
   sandbox time/memory, `WORKFLOW_HTTP_TIMEOUT_S`, the model timeout), `WORKFLOW_NODE_OUTPUT_BYTES` per node output,
   `MAX_CONCURRENT_WORKFLOW_RUNS` queued+running executions (429 beyond).
4. Cancellation is cooperative: checked before each node, so a node already running finishes first.
5. Executions run inside the API process. After an API restart, queued/running executions are marked `failed`
   ("interrupted") and can be retried.

## Validation report

Four layers, kept apart because passing one says nothing about the others:

| Layer | Filled by | Checks |
|---|---|---|
| `static` | validator | strict schema (unknown fields/types refused), ≤50 nodes / ≤100 connections, unique ids, one trigger, no incoming connection into the trigger, nothing after an output, no cycles, every node reachable, handle rules, condition branches, references point to earlier nodes or the input, Skill exists and required inputs are mapped, database key/value present, unsupported triggers |
| `security` | validator | Skill run policy (code `verified`, instructions `validated`), Skill permissions no run grants (`network`, `filesystem-write`), HTTP host on the allowlist (or test-only mock), no credentials in headers, warnings for data sent to the model |
| `execution` | the latest TEST run of that version | `not_run` / `passed` / `failed` |
| `approval` | a person | `not_approved` / `approved` |

`runnable.test` and `runnable.run` say whether the version may run as a test and in production. **Passing static and
security checks does not make a workflow correct or safe**: run a test with realistic input, inspect every node, and
approve deliberately.

## Testing a workflow

In the editor's **Test run** tab: give a JSON sample input and optionally the expected output, run, and inspect each
node's resolved input, output or error and duration. Nodes that used a mock carry a **MOCKED** badge and a note that no
request was made. Expected vs actual output is compared structurally (key order ignored). Test runs write records to
the `test` namespace and notifications marked `test`.

## API (local-only `/studio`, same guard as the rest of the Studio)

| Method & path | Purpose |
|---|---|
| `GET /studio/workflows/catalog` | node types with honest status, not-implemented list, HTTP allowlist, limits |
| `POST /studio/workflows/validate` `{definition}` | report without saving |
| `POST /studio/workflows/generate` `{prompt, model?}` | AI draft + explanation + report; **not saved**; 503 model down, 422 unusable output |
| `POST /studio/workflows/import` `{document}` | native `aab-workflow` or n8n JSON → draft + mapped/warnings/unmapped + report; not saved |
| `GET /studio/workflows` · `POST /studio/workflows` | list · create (version 1) |
| `GET /studio/workflows/{id}` · `PATCH` · `DELETE` | detail with history · rename/describe · delete (refused while an execution is active) |
| `POST /studio/workflows/{id}/versions` · `GET …/versions/{n}` | save next version · read a version |
| `POST /studio/workflows/{id}/versions/{n}/approve` | human approval (409 if invalid now or mock-dependent) |
| `GET /studio/workflows/{id}/versions/{n}/export/{native\|n8n}` | export document + warnings (never credentials) |
| `POST /studio/workflows/{id}/duplicate` | copy the latest definition into a new workflow |
| `POST /studio/workflows/{id}/executions` `{input, mode, version?}` | start a run (202); 409 invalid / not approved / mock-only; 413 input too large; 429 too many runs |
| `GET /studio/workflows/{id}/executions` · `GET /studio/executions?status=` | history |
| `GET /studio/executions/{id}` | execution with node results and notifications |
| `POST /studio/executions/{id}/cancel` · `…/retry` | cancel an active run · retry a failed/cancelled one (same version, input, mode) |
| `GET /studio/notifications?unread=` · `POST /studio/notifications/{id}/read` | in-app notifications |
| `GET /studio/workflow-stats` | dashboard counts from stored rows |

## n8n interoperability (foundation, not full compatibility)

- **Import** (`app/workflows/n8n.py`): manual/webhook/schedule triggers (as manual, with a warning), IF (v1 and v2,
  first condition), Set (v1–v3), No-Op, HTTP Request, email/chat senders (as in-app notifications, with a warning),
  OpenAI/LLM nodes (as AI steps). Simple expressions `{{ $json.a.b }}` and `{{ $('Node').item.json.a }}` become
  references; anything else is kept as text and listed for review. **Code/Function/Execute Command nodes are refused**
  (they would run code outside the sandbox). Credentials are dropped.
- **Export**: Skill nodes become HTTP Request nodes calling this platform's `/v1/skills/<slug>/run`; the user creates
  an n8n Header Auth credential (`Authorization: Bearer aab_…`) in n8n. AI, database and notify nodes become No-Op
  placeholders carrying their configuration in the notes. No key or credential is ever written into the file.
- **Evidence**: tested with hand-written documents in n8n's documented export format and round trips
  (export → import). **Not verified against a running n8n instance**; the n8n REST API (pushing/pulling workflows) is
  not integrated.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `WORKFLOW_HTTP_ALLOWLIST` | empty | comma-separated exact hostnames HTTP nodes may call; empty = no real HTTP calls |
| `WORKFLOW_TIMEOUT_S` | 120 | wall clock for one execution |
| `WORKFLOW_HTTP_TIMEOUT_S` | 10 | one HTTP request |
| `WORKFLOW_NODE_OUTPUT_BYTES` | 262144 | largest node output (and HTTP response) |
| `MAX_CONCURRENT_WORKFLOW_RUNS` | 4 | queued + running executions |

## Not implemented

Loops / for-each, webhook and schedule triggers, email/chat notification channels, external database connectors,
credential storage for HTTP nodes (by design: credentials are refused in definitions), per-user permissions (the
Studio is single-user and local-only), a workflow API under `/v1`, and live n8n API integration. Workflows are
hidden in the public Demo Mode (its backend has no workflow routes).

## Code

`apps/api/app/workflows/` (`schema.py`, `refs.py`, `validation.py`, `nodes.py`, `engine.py`, `generator.py`,
`n8n.py`), `apps/api/app/api/workflows.py`, migration `0005_workflows.py`; Web Studio `apps/web/src/workflows/`,
`pages/Workflows.tsx`, `pages/Executions.tsx`; tests `apps/api/tests/test_workflow_*.py`,
`apps/web/src/workflows/*.test.ts(x)`, `apps/web/e2e/workflows.spec.ts`.
