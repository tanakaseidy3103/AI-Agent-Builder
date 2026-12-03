"""Deterministic workflow validation. Never executes anything.

The report keeps four layers apart, because passing one says nothing about the others:
  static     schema, graph shape (one trigger, no cycles, everything reachable), handles, references, Skill inputs
  security   Skill run policy and permissions, network allowlist, data sent to the model
  execution  filled in by test runs (app.workflows.engine), never by this module
  approval   a human approves a version before production runs (API), never this module
A workflow can be valid for TEST runs (mocks allowed) and still not for production runs (`runnable.run`).
"""
from collections import defaultdict, deque
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import settings
from app.workflows import refs
from app.workflows.schema import Definition, Node


def _check(checks: list, cid: str, layer: str, status: str, message: str, node: str | None = None) -> None:
    checks.append({"id": cid, "layer": layer, "status": status, "message": message, "node": node})


def allowlisted_hosts() -> set[str]:
    return {h.strip().lower() for h in settings.workflow_http_allowlist.split(",") if h.strip()}


def topo_order(d: Definition) -> list[str] | None:
    """Kahn's algorithm; None when the graph has a cycle."""
    indeg = {n.id: 0 for n in d.nodes}
    out = defaultdict(list)
    for e in d.edges:
        if e.source in indeg and e.target in indeg:
            out[e.source].append(e.target)
            indeg[e.target] += 1
    q = deque(nid for nid in indeg if indeg[nid] == 0)
    order = []
    while q:
        nid = q.popleft()
        order.append(nid)
        for t in out[nid]:
            indeg[t] -= 1
            if indeg[t] == 0:
                q.append(t)
    return order if len(order) == len(indeg) else None


def ancestors(d: Definition) -> dict[str, set[str]]:
    parents = defaultdict(set)
    for e in d.edges:
        parents[e.target].add(e.source)
    memo: dict[str, set[str]] = {}

    def walk(nid: str, seen: frozenset) -> set[str]:
        if nid in memo:
            return memo[nid]
        acc: set[str] = set()
        for p in parents[nid]:
            if p not in seen:
                acc |= {p} | walk(p, seen | {p})
        memo[nid] = acc
        return acc
    return {n.id: walk(n.id, frozenset({n.id})) for n in d.nodes}


def _schema_errors(e: ValidationError) -> list[str]:
    out = []
    for err in e.errors()[:15]:
        loc = ".".join(str(x) for x in err["loc"] if not (isinstance(x, str) and x in ("TriggerNode", "SkillNode")))
        out.append(f"{loc}: {err['msg']}")
    return out


def validate(raw: dict, s: Session | None = None) -> tuple[dict, Definition | None]:
    checks: list[dict] = []
    try:
        d = Definition.model_validate(raw)
    except ValidationError as e:
        for msg in _schema_errors(e):
            _check(checks, "schema", "static", "fail", msg)
        return _report(checks, None), None
    _check(checks, "schema", "static", "pass", f"{len(d.nodes)} nodes, {len(d.edges)} edges, format {d.format_version}")
    by_id: dict[str, Node] = {}
    for n in d.nodes:
        if n.id in by_id:
            _check(checks, "graph.unique_ids", "static", "fail", f"duplicate node id '{n.id}'", n.id)
        by_id[n.id] = n
    _graph(d, by_id, checks)
    _references(d, by_id, checks)
    for n in d.nodes:
        _node(n, d, checks, s)
    return _report(checks, d), d


def _graph(d: Definition, by_id: dict, checks: list) -> None:
    triggers = [n for n in d.nodes if n.type == "trigger"]
    if len(triggers) != 1:
        _check(checks, "graph.trigger", "static", "fail", f"exactly one trigger is required, found {len(triggers)}")
    seen_edges, edge_ids = set(), set()
    for e in d.edges:
        if e.id in edge_ids:
            _check(checks, "graph.edges", "static", "fail", f"duplicate edge id '{e.id}'")
        edge_ids.add(e.id)
        missing = [x for x in (e.source, e.target) if x not in by_id]
        if missing:
            _check(checks, "graph.edges", "static", "fail", f"edge '{e.id}' points to unknown node(s) {missing}")
            continue
        if e.source == e.target:
            _check(checks, "graph.edges", "static", "fail", f"edge '{e.id}' connects '{e.source}' to itself", e.source)
        if (e.source, e.target, e.source_handle) in seen_edges:
            _check(checks, "graph.edges", "static", "fail", f"duplicate connection {e.source} -> {e.target}", e.source)
        seen_edges.add((e.source, e.target, e.source_handle))
        src = by_id[e.source]
        if by_id[e.target].type == "trigger":
            _check(checks, "graph.edges", "static", "fail", f"the trigger '{e.target}' cannot have incoming connections", e.target)
        if src.type == "condition" and e.source_handle not in ("true", "false", "error"):
            _check(checks, "graph.handles", "static", "fail",
                   f"connections leaving condition '{src.id}' must be labelled 'true' or 'false'", src.id)
        if src.type != "condition" and e.source_handle in ("true", "false"):
            _check(checks, "graph.handles", "static", "fail",
                   f"'{src.id}' is not a condition: its connections cannot be labelled '{e.source_handle}'", src.id)
        if src.type == "output":
            _check(checks, "graph.edges", "static", "fail", f"output '{src.id}' must be the end of a path", src.id)
    errors_out = defaultdict(int)
    for e in d.edges:
        if e.source_handle == "error":
            errors_out[e.source] += 1
    for nid, n in errors_out.items():
        if n > 1:
            _check(checks, "graph.handles", "static", "fail", f"'{nid}' has {n} error connections; at most one", nid)
    if topo_order(d) is None:
        _check(checks, "graph.acyclic", "static", "fail",
               "the workflow has a cycle; loops are not supported (this is what prevents infinite execution)")
    else:
        _check(checks, "graph.acyclic", "static", "pass", "no cycles")
    if len(triggers) == 1:
        reach, q, out = {triggers[0].id}, deque([triggers[0].id]), defaultdict(list)
        for e in d.edges:
            out[e.source].append(e.target)
        while q:
            for t in out[q.popleft()]:
                if t not in reach:
                    reach.add(t)
                    q.append(t)
        unreachable = [n.id for n in d.nodes if n.id not in reach]
        if unreachable:
            _check(checks, "graph.reachable", "static", "fail",
                   f"not connected to the trigger: {', '.join(unreachable)}")
        else:
            _check(checks, "graph.reachable", "static", "pass", "every node is reachable from the trigger")
    for n in d.nodes:
        if n.type == "condition" and not any(e.source == n.id and e.source_handle in ("true", "false") for e in d.edges):
            _check(checks, "graph.handles", "static", "fail", f"condition '{n.id}' has no 'true' or 'false' branch", n.id)
    if not any(n.type == "output" for n in d.nodes):
        _check(checks, "graph.output", "static", "warn",
               "no output node: the result will be the output of the last node that ran")


def _references(d: Definition, by_id: dict, checks: list) -> None:
    anc = ancestors(d)
    bad = 0
    for n in d.nodes:
        for path in refs.refs_in(n.config.model_dump()):
            root = path.split(".")[0]
            target = refs.node_of(path)
            if root not in ("input", "nodes"):
                _check(checks, "refs", "static", "fail", f"'{n.id}': unknown reference {{{{{path}}}}}", n.id)
                bad += 1
            elif root == "nodes" and target not in by_id:
                _check(checks, "refs", "static", "fail", f"'{n.id}': {{{{{path}}}}} names a node that does not exist", n.id)
                bad += 1
            elif root == "nodes" and target not in anc.get(n.id, set()):
                _check(checks, "refs", "static", "fail",
                       f"'{n.id}': {{{{{path}}}}} uses '{target}', which does not run before it", n.id)
                bad += 1
            elif root == "nodes" and len(path.split(".")) > 2 and path.split(".")[2] not in ("output", "error", "status"):
                _check(checks, "refs", "static", "fail",
                       f"'{n.id}': {{{{{path}}}}}: use nodes.<id>.output, .error or .status", n.id)
                bad += 1
    if not bad:
        _check(checks, "refs", "static", "pass", "every reference points to an earlier node or to the input")


def _node(n: Node, d: Definition, checks: list, s: Session | None) -> None:
    c = n.config
    if n.type == "trigger" and c.kind != "manual":
        _check(checks, "node.trigger", "static", "fail",
               f"'{n.id}': {c.kind} triggers are not implemented; use a manual trigger", n.id)
    elif n.type == "skill":
        _skill(n, checks, s)
    elif n.type == "ai":
        _check(checks, "security.model", "security", "warn",
               f"'{n.id}': sends data to the configured model server; its answer is not deterministic", n.id)
    elif n.type == "http":
        parts = urlsplit(c.url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not host or "{" in parts.netloc or "@" in parts.netloc:
            _check(checks, "node.http", "static", "fail",
                   f"'{n.id}': the URL needs http(s) and a literal host (references are allowed only in the path or query)",
                   n.id)
        elif host in allowlisted_hosts():
            _check(checks, "security.network", "security", "pass", f"'{n.id}': {host} is on the allowlist", n.id)
        elif c.mock_response is not None:
            _check(checks, "security.network", "security", "warn",
                   f"'{n.id}': {host} is not on WORKFLOW_HTTP_ALLOWLIST: test runs use the MOCKED response, "
                   "production runs are refused", n.id)
        else:
            _check(checks, "security.network", "security", "fail",
                   f"'{n.id}': {host} is not on WORKFLOW_HTTP_ALLOWLIST (add it there, or give the node a mock "
                   "response for test runs)", n.id)
        if any(k.lower() in ("authorization", "cookie", "x-api-key") for k in c.headers):
            _check(checks, "security.credentials", "security", "fail",
                   f"'{n.id}': credentials must not be stored in a workflow definition (header "
                   f"{[k for k in c.headers if k.lower() in ('authorization', 'cookie', 'x-api-key')]})", n.id)
    elif n.type == "database":
        if c.operation in ("put", "get", "delete") and c.key in (None, ""):
            _check(checks, "node.database", "static", "fail", f"'{n.id}': '{c.operation}' needs a key", n.id)
        if c.operation == "put" and c.value is None:
            _check(checks, "node.database", "static", "fail", f"'{n.id}': 'put' needs a value", n.id)


def _skill(n: Node, checks: list, s: Session | None) -> None:
    c = n.config
    if s is None:
        return
    from app.skills import runner  # local import: keeps the schema module free of database code
    try:
        v = runner.runnable_version(s, c.skill, c.version)
    except runner.SkillNotFound:
        _check(checks, "node.skill", "static", "fail", f"'{n.id}': Skill '{c.skill}' does not exist", n.id)
        return
    except runner.SkillNotRunnable as e:
        _check(checks, "security.skill_status", "security", "fail", f"'{n.id}': {e}", n.id)
        return
    m = v.manifest
    if c.version is None:
        _check(checks, "node.skill", "static", "warn",
               f"'{n.id}': no version pinned; runs use the newest runnable version (now {v.version})", n.id)
    ungranted = sorted(set(m.get("permissions", [])) & {"network", "filesystem-write"})
    if ungranted:
        _check(checks, "security.permissions", "security", "fail", f"'{n.id}': Skill needs {ungranted}, which no "
               "workflow run grants", n.id)
    schema = m.get("input_schema") or {}
    if isinstance(c.input, dict):
        missing = [k for k in schema.get("required", []) if k not in c.input]
        if missing:
            _check(checks, "node.skill_input", "static", "fail", f"'{n.id}': input misses required {missing} of "
                   f"{c.skill}@{v.version}", n.id)
        else:
            _check(checks, "node.skill_input", "static", "pass", f"'{n.id}': {c.skill}@{v.version} ({v.kind}, {v.status})", n.id)
    elif not (isinstance(c.input, str) and refs.REF.fullmatch(c.input.strip())):
        _check(checks, "node.skill_input", "static", "fail", f"'{n.id}': input must be an object or one reference", n.id)
    if v.kind == "instructions":
        _check(checks, "security.model", "security", "warn",
               f"'{n.id}': instruction Skill answered by the model; output is text and not deterministic", n.id)


def _report(checks: list, d: Definition | None) -> dict:
    fails = [c for c in checks if c["status"] == "fail"]
    static_fail = any(c["layer"] == "static" for c in fails)
    security_fail = any(c["layer"] == "security" for c in fails)
    # a network check that only passes thanks to a mock is fine for tests, not for production
    mocked_only = any(c["id"] == "security.network" and c["status"] == "warn" for c in checks)
    status = "valid" if not fails else "invalid"
    return {
        "status": status,
        "layers": {"static": "fail" if static_fail else "pass",
                   "security": "fail" if security_fail else ("warn" if any(c["layer"] == "security" and c["status"] == "warn"
                                                                            for c in checks) else "pass"),
                   "execution": "not_run", "approval": "not_approved"},
        "runnable": {"test": status == "valid", "run": status == "valid" and not mocked_only},
        "checks": checks,
        "summary": {"passed": sum(c["status"] == "pass" for c in checks), "failed": len(fails),
                    "warnings": sum(c["status"] == "warn" for c in checks)},
        "note": "Static and security checks only. Passing them does not make a workflow safe or correct: run a test "
                "with sample input, and approve the version before production runs.",
    }
