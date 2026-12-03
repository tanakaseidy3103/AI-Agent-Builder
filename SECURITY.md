# Security policy

## Reporting a vulnerability

**Please do not open a public issue for a security problem.**

Use GitHub's **private vulnerability reporting**: on the repository page, *Security* → *Report a vulnerability*.
(If that button is missing, the owner has not enabled it yet; contact the repository owner, GitHub `tanakaseidy3103`,
privately through their profile and ask for a private channel. Do not include exploit details in that first message.)

Please include: the affected component (API route, sandbox, workflow node, web page, VS Code extension, export), the
version or commit, steps to reproduce on a local installation, the impact you expect, and whether you tested a
public instance (please don't: test your own local installation).

This is a volunteer project. Reports are acknowledged on a best-effort basis; fixes are developed in private and
published with a note crediting the reporter, unless you prefer to stay anonymous. There is no bug bounty.

## Supported versions

Only the latest commit of the default branch is supported. There are no tagged releases yet.

## Scope and security model

What the code enforces, what it does not, and the tests that prove each boundary are documented in
**[docs/SECURITY.md](docs/SECURITY.md)**. In short:

- The Studio API (`/studio`, `/v1`) is **single-user and local-only**: it trusts loopback clients and has no user
  accounts. Exposing it on a network is unsupported; see [docs/SELF_HOSTING.md](docs/SELF_HOSTING.md).
- Generated code runs only in a locked-down Docker container (no network, read-only filesystem, no capabilities,
  resource limits). Static validation is defence in depth, not a boundary.
- Workflows are declarative; HTTP nodes reach only hosts on `WORKFLOW_HTTP_ALLOWLIST`.
- Exported Skills run outside the sandbox, in the user's own AI tool: review them before installing.

Reports about these documented, accepted limits are still welcome if you found a way to make them worse.
