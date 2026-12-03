"""n8n interoperability foundation: best-effort conversion of n8n workflow JSON to a DRAFT and back.

NOT full compatibility. Mapped: manual/webhook/schedule triggers (as manual), IF, Set, HTTP Request, No-Op, email/chat
senders (as in-app notifications) and OpenAI/LLM nodes (as an AI step). Simple n8n expressions ({{ $json.a.b }},
{{ $('Node').item.json.a }}) become references; anything else (JavaScript, Code/Function nodes, database nodes, ...)
is reported as unmapped and NOT imported, because AI Agent Builder never runs code outside sandboxed Skills.
Credentials are never imported or exported. Tested against hand-written fixtures in n8n's documented JSON format;
not yet verified against a running n8n instance.
"""
import json
import re
from collections import defaultdict
from typing import Any

from app.workflows.schema import node_id_from

TRIGGERS = {"n8n-nodes-base.manualTrigger", "n8n-nodes-base.start", "n8n-nodes-base.webhook",
            "n8n-nodes-base.scheduleTrigger", "n8n-nodes-base.cron", "n8n-nodes-base.formTrigger"}
SENDERS = {"n8n-nodes-base.emailSend", "n8n-nodes-base.gmail", "n8n-nodes-base.slack", "n8n-nodes-base.telegram",
           "n8n-nodes-base.microsoftTeams", "n8n-nodes-base.discord"}
AI = {"@n8n/n8n-nodes-langchain.openAi", "@n8n/n8n-nodes-langchain.agent", "@n8n/n8n-nodes-langchain.chainLlm",
      "n8n-nodes-base.openAi"}
CODE = {"n8n-nodes-base.code", "n8n-nodes-base.function", "n8n-nodes-base.functionItem", "n8n-nodes-base.executeCommand"}
EXPR_JSON = re.compile(r"\$json((?:\.[A-Za-z_][\w]*|\[\d+\])*)")
EXPR_NODE = re.compile(r"\$\(\s*['\"]([^'\"]+)['\"]\s*\)\.(?:item|first\(\)|last\(\))\.json((?:\.[A-Za-z_][\w]*|\[\d+\])*)")
EXPR_BLOCK = re.compile(r"\{\{\s*(.*?)\s*\}\}")
IF_OPS = {"larger": "gt", "largerEqual": "gte", "smaller": "lt", "smallerEqual": "lte", "equal": "eq", "notEqual": "ne",
          "contains": "contains", "notContains": "not_contains", "isEmpty": "empty", "isNotEmpty": "not_empty",
          "gt": "gt", "gte": "gte", "lt": "lt", "lte": "lte", "equals": "eq", "notEquals": "ne", "exists": "exists",
          "notExists": "not_exists", "empty": "empty", "notEmpty": "not_empty"}


def _path(p: str) -> str:
    return ".".join(x for x in re.split(r"[.\[\]]", p) if x)


class _Expr:
    """Translates simple n8n expressions; records what it could not."""

    def __init__(self, names: dict[str, str], trigger_name: str | None):
        self.names, self.trigger, self.unsupported = names, trigger_name, []

    def ref(self, name: str | None, path: str) -> str:
        if name is None or name == self.trigger:
            return "{{input" + (f".{path}" if path else "") + "}}"
        return "{{nodes." + self.names[name] + ".output" + (f".{path}" if path else "") + "}}"

    def value(self, v: Any, prev: str | None) -> Any:
        if isinstance(v, dict):
            return {k: self.value(x, prev) for k, x in v.items()}
        if isinstance(v, list):
            return [self.value(x, prev) for x in v]
        if not isinstance(v, str) or not v.startswith("="):
            return v
        text = v[1:]

        def block(m: re.Match) -> str:
            inner = m.group(1).strip()
            nm = EXPR_NODE.fullmatch(inner)
            if nm and nm.group(1) in self.names:
                return self.ref(nm.group(1), _path(nm.group(2)))
            jm = EXPR_JSON.fullmatch(inner)
            if jm:
                return self.ref(prev, _path(jm.group(1)))
            self.unsupported.append(inner)
            return m.group(0)
        return EXPR_BLOCK.sub(block, text)


def import_workflow(doc: dict) -> dict:
    """n8n JSON -> {name, definition, mapped, warnings, unmapped}. Nothing is saved."""
    if not isinstance(doc, dict) or not isinstance(doc.get("nodes"), list) or not isinstance(doc.get("connections"), dict):
        raise ValueError("not an n8n workflow export: expected 'nodes' (list) and 'connections' (object)")
    warnings, unmapped, mapped = [], [], []
    taken: set[str] = set()
    names: dict[str, str] = {}
    trigger_name = None
    for n in doc["nodes"]:
        if not isinstance(n, dict) or "name" not in n or "type" not in n:
            raise ValueError("every n8n node needs 'name' and 'type'")
        if n["type"] in TRIGGERS and trigger_name is None:
            trigger_name = n["name"]
            names[n["name"]] = "start"
            taken.add("start")
        elif n["type"] != "n8n-nodes-base.stickyNote":
            names[n["name"]] = node_id_from(n["name"], taken)
    parents: dict[str, list[str]] = defaultdict(list)
    for src, outs in doc["connections"].items():
        for branch in (outs or {}).get("main", []) or []:
            for c in branch or []:
                parents[c.get("node")].append(src)
    ex = _Expr(names, trigger_name)
    nodes, skip = [], set()
    for n in doc["nodes"]:
        t, p, name = n["type"], n.get("parameters") or {}, n["name"]
        if t == "n8n-nodes-base.stickyNote":
            continue
        prev = parents[name][0] if parents[name] else None
        if n.get("credentials"):
            warnings.append(f"'{name}': credentials were not imported (configure access on the AI Agent Builder side)")
        node: dict | None = None
        if name == trigger_name:
            node = {"id": "start", "type": "trigger", "config": {"kind": "manual"}}
            if t not in ("n8n-nodes-base.manualTrigger", "n8n-nodes-base.start"):
                warnings.append(f"'{name}' ({t.split('.')[-1]}) imported as a MANUAL trigger: webhook and schedule "
                                "triggers are not implemented")
        elif t in TRIGGERS:
            unmapped.append({"node": name, "type": t, "reason": "a second trigger; AI Agent Builder supports one"})
        elif t == "n8n-nodes-base.if":
            node = _if(name, p, ex, prev, warnings)
        elif t == "n8n-nodes-base.set":
            node = {"type": "transform", "config": {"output": ex.value(_set_fields(p), prev)}}
        elif t == "n8n-nodes-base.noOp":
            node = {"type": "transform", "config": {"output": ex.ref(prev, "") if prev else {}}}
        elif t == "n8n-nodes-base.httpRequest":
            node = _http(name, p, ex, prev, warnings)
        elif t in SENDERS:
            msg = p.get("text") or p.get("message") or p.get("html") or p.get("subject") or f"{name}"
            to = p.get("toEmail") or p.get("channel") or p.get("chatId") or p.get("sendTo") or "team"
            node = {"type": "notify", "config": {"channel": "in_app", "recipient": str(ex.value(to, prev))[:200] or "team",
                                                 "message": str(ex.value(msg, prev))[:4000] or name}}
            warnings.append(f"'{name}' ({t.split('.')[-1]}) imported as an IN-APP notification: external channels are "
                            "not implemented")
        elif t in AI:
            text = p.get("text") or p.get("prompt") or _first_message(p) or ""
            if not text:
                warnings.append(f"'{name}': no prompt found; edit the AI step")
            node = {"type": "ai", "config": {"prompt": str(ex.value(text, prev)) or f"(prompt of n8n node {name})"}}
        elif t in CODE:
            unmapped.append({"node": name, "type": t, "reason": "runs JavaScript/commands; AI Agent Builder does not run "
                             "code outside sandboxed Skills. Rebuild it as a Skill."})
        else:
            unmapped.append({"node": name, "type": t, "reason": "no equivalent node type yet"})
        if node is None:
            skip.add(name)
            continue
        node.setdefault("id", names[name])
        node["label"] = name[:80]
        pos = n.get("position")
        if isinstance(pos, list) and len(pos) == 2:
            node["position"] = {"x": float(pos[0]), "y": float(pos[1])}
        nodes.append(node)
        mapped.append({"node": name, "type": t, "as": node["type"]})
    edges, i = [], 0
    types = {n["label"]: n["type"] for n in nodes}
    for src, outs in doc["connections"].items():
        if src in skip or src not in names:
            continue
        for b, branch in enumerate((outs or {}).get("main", []) or []):
            for c in branch or []:
                tgt = c.get("node")
                if tgt in skip or tgt not in names:
                    warnings.append(f"connection {src} -> {tgt} dropped (target not imported)")
                    continue
                handle = ("true" if b == 0 else "false") if types.get(src) == "condition" else ("error" if b == 1 else None)
                i += 1
                edges.append({"id": f"e{i}", "source": names[src], "target": names[tgt], "source_handle": handle})
    if trigger_name is None:
        warnings.append("the n8n workflow has no trigger; a manual trigger must be added before it can run")
    for u in sorted(set(ex.unsupported)):
        warnings.append(f"expression not translated (kept as text, review it): {{{{ {u} }}}}")
    return {"name": str(doc.get("name") or "Imported from n8n")[:120], "definition": {"format_version": 1, "nodes": nodes,
            "edges": edges}, "mapped": mapped, "warnings": warnings, "unmapped": unmapped}


def _set_fields(p: dict) -> dict:
    out: dict = {}
    for a in ((p.get("assignments") or {}).get("assignments") or []):  # Set v3.3+
        if isinstance(a, dict) and a.get("name"):
            out[a["name"]] = a.get("value")
    for group in (p.get("values") or {}).values():  # Set v1/v2
        for a in group or []:
            if isinstance(a, dict) and a.get("name"):
                out[a["name"]] = a.get("value")
    if not out and isinstance(p.get("jsonOutput"), str):
        try:
            out = json.loads(p["jsonOutput"].lstrip("="))
        except ValueError:
            pass
    return out


def _if(name: str, p: dict, ex: _Expr, prev: str | None, warnings: list) -> dict:
    conds = (p.get("conditions") or {})
    rows = []
    if isinstance(conds.get("conditions"), list):  # IF v2
        rows = [(c.get("leftValue"), (c.get("operator") or {}).get("operation"), c.get("rightValue")) for c in conds["conditions"]]
    else:  # IF v1: {number: [...], string: [...], boolean: [...]}
        for group in ("number", "string", "boolean", "dateTime"):
            rows += [(c.get("value1"), c.get("operation", "equal"), c.get("value2")) for c in conds.get(group) or []]
    if not rows:
        warnings.append(f"'{name}': no condition found; set one before running")
        return {"type": "condition", "config": {"left": None, "op": "exists"}}
    if len(rows) > 1:
        warnings.append(f"'{name}': {len(rows)} conditions combined in n8n; only the first was imported")
    left, op, right = rows[0]
    if op not in IF_OPS:
        warnings.append(f"'{name}': operator '{op}' not supported; imported as 'eq'")
    return {"type": "condition", "config": {"left": ex.value(left, prev), "op": IF_OPS.get(op, "eq"),
                                            "right": ex.value(right, prev)}}


def _http(name: str, p: dict, ex: _Expr, prev: str | None, warnings: list) -> dict:
    method = str(p.get("method") or p.get("requestMethod") or "GET").upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        warnings.append(f"'{name}': method {method} not supported; imported as GET")
        method = "GET"
    cfg: dict = {"method": method, "url": str(ex.value(p.get("url") or "", prev))}
    body = p.get("jsonBody") or p.get("bodyParametersJson")
    if isinstance(body, str) and body.strip():
        try:
            cfg["body"] = ex.value(json.loads(body.lstrip("=")), prev)
        except ValueError:
            warnings.append(f"'{name}': request body is an expression, not JSON; not imported")
    if p.get("authentication") not in (None, "none"):
        warnings.append(f"'{name}': uses n8n authentication; credentials are never imported")
    warnings.append(f"'{name}': add its host to WORKFLOW_HTTP_ALLOWLIST, or give it a mock response for test runs")
    return {"type": "http", "config": cfg}


def _first_message(p: dict) -> str:
    msgs = ((p.get("messages") or {}).get("values") or (p.get("messages") or {}).get("messageValues") or [])
    return next((m.get("content") or m.get("message") for m in msgs if isinstance(m, dict)), "")


# ------------------------------------------------------------------ export


def _n8n_expr(value: Any, label_of: dict[str, str], trigger_label: str) -> Any:
    from app.workflows.refs import REF
    if isinstance(value, dict):
        return {k: _n8n_expr(v, label_of, trigger_label) for k, v in value.items()}
    if isinstance(value, list):
        return [_n8n_expr(v, label_of, trigger_label) for v in value]
    if not isinstance(value, str) or not REF.search(value):
        return value

    def sub(m: re.Match) -> str:
        parts = m.group(1).split(".")
        if parts[0] == "input":
            node, rest = trigger_label, parts[1:]
        else:
            node, rest = label_of.get(parts[1], parts[1]), parts[3:]
        return "{{ $('" + node + "').item.json" + "".join(f".{x}" if not x.isdigit() else f"[{x}]" for x in rest) + " }}"
    return "=" + REF.sub(sub, value)


def export_workflow(name: str, definition: dict, api_base: str = "http://localhost:8000") -> dict:
    """AI Agent Builder definition -> n8n JSON + warnings. Skill nodes become HTTP calls to this platform's /v1 API."""
    label_of = {n["id"]: (n.get("label") or n["id"]) for n in definition["nodes"]}
    if len(set(label_of.values())) != len(label_of):  # n8n identifies nodes by unique name
        label_of = {nid: f"{lbl} ({nid})" for nid, lbl in label_of.items()}
    trigger = next((n["id"] for n in definition["nodes"] if n["type"] == "trigger"), "start")
    tl = label_of.get(trigger, "Start")
    warnings, nodes = [], []
    for i, n in enumerate(definition["nodes"]):
        c, lbl = n.get("config") or {}, label_of[n["id"]]
        pos = n.get("position") or {"x": i * 260, "y": 0}
        out = {"id": n["id"], "name": lbl, "position": [int(pos.get("x", 0)), int(pos.get("y", 0))], "parameters": {}}
        e = lambda v: _n8n_expr(v, label_of, tl)  # noqa: E731
        if n["type"] == "trigger":
            out |= {"type": "n8n-nodes-base.manualTrigger", "typeVersion": 1}
        elif n["type"] in ("transform", "output"):
            raw = json.dumps(c.get("output"), ensure_ascii=False)
            converted = _n8n_expr(raw, label_of, tl)  # "=…" when it contains references, else plain JSON
            out |= {"type": "n8n-nodes-base.set", "typeVersion": 3.4,
                    "parameters": {"mode": "raw", "jsonOutput": converted}}
        elif n["type"] == "condition":
            op = {v: k for k, v in IF_OPS.items() if k in ("gt", "gte", "lt", "lte", "equals", "notEquals", "contains",
                                                            "notContains", "exists", "notExists", "empty", "notEmpty")}
            out |= {"type": "n8n-nodes-base.if", "typeVersion": 2, "parameters": {"conditions": {"conditions": [
                {"leftValue": e(c.get("left")), "rightValue": e(c.get("right")),
                 "operator": {"type": "number" if c.get("op") in ("gt", "gte", "lt", "lte") else "string",
                              "operation": op.get(c.get("op"), "equals")}}], "combinator": "and"}}}
        elif n["type"] == "http":
            p = {"method": c.get("method", "GET"), "url": e(c.get("url"))}
            if c.get("body") is not None:
                p |= {"sendBody": True, "specifyBody": "json", "jsonBody": _n8n_expr(json.dumps(c["body"]), label_of, tl)}
            out |= {"type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "parameters": p}
        elif n["type"] == "skill":
            body = {"input": c.get("input") or {}} | ({"version": c["version"]} if c.get("version") else {})
            out |= {"type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "parameters": {
                "method": "POST", "url": f"{api_base.rstrip('/')}/v1/skills/{c.get('skill')}/run",
                "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
                "sendBody": True, "specifyBody": "json", "jsonBody": _n8n_expr(json.dumps(body), label_of, tl)}}
            warnings.append(f"'{lbl}': calls AI Agent Builder /v1 at {api_base}; create an n8n Header Auth credential "
                            "'Authorization: Bearer aab_…' (no key is included in this file)")
        else:  # ai, database, notify: no credential-free n8n equivalent
            out |= {"type": "n8n-nodes-base.noOp", "typeVersion": 1,
                    "notes": f"AI Agent Builder '{n['type']}' node: replace with an n8n node. Config: "
                             + json.dumps(c, ensure_ascii=False)[:500]}
            warnings.append(f"'{lbl}' ({n['type']}) exported as a No-Op placeholder with its configuration in the notes")
        nodes.append(out)
    connections: dict = {}
    for ed in definition.get("edges", []):
        src = label_of[ed["source"]]
        idx = 1 if ed.get("source_handle") in ("false", "error") else 0
        if ed.get("source_handle") == "error":
            warnings.append(f"'{src}': error connection exported as a second output; enable 'continue (using error "
                            "output)' on that node in n8n")
        main = connections.setdefault(src, {"main": []})["main"]
        while len(main) <= idx:
            main.append([])
        main[idx].append({"node": label_of[ed["target"]], "type": "main", "index": 0})
    return {"workflow": {"name": name, "nodes": nodes, "connections": connections, "settings": {"executionOrder": "v1"},
                         "meta": {"generatedBy": "AI Agent Builder (best-effort export, not verified in n8n)"}},
            "warnings": warnings}
