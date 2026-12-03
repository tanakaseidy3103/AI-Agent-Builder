"""Executors for each node type. Each receives the node's configuration with references already resolved.

Nothing here runs generated code: Skill nodes go through app.skills.runner (code Skills only inside the Docker
sandbox), and every other node is declarative. Failures raise NodeError with a message safe to show the user.
"""
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.llm import LLMError, LLMProvider
from app.models import WorkflowNotification, WorkflowRecord
from app.skills import runner
from app.skills.jsonschema_lite import validate as schema_validate

AI_SYSTEM = "You are one step of a business workflow. Answer the request concisely. Reply with the answer only."
MAX_LIST = 100


class NodeError(RuntimeError):
    """A node failed. The message is shown to the user and may be routed to an error branch."""


@dataclass
class NodeResult:
    output: Any
    branch: str | None = None  # condition nodes: "true" | "false"
    mocked: bool = False
    detail: dict = field(default_factory=dict)


@dataclass
class RunContext:
    s: Session
    provider: LLMProvider
    workflow_id: str
    execution_id: str
    mode: str  # test | run
    input: dict


def run_node(node_type: str, cfg: dict, rc: RunContext) -> NodeResult:
    return EXECUTORS[node_type](cfg, rc)


def _trigger(cfg: dict, rc: RunContext) -> NodeResult:
    schema = cfg.get("input_schema")
    if schema:
        errors = schema_validate(schema, rc.input)
        if errors:
            raise NodeError(f"the run input does not match the trigger's input_schema: {errors[:3]}")
    return NodeResult(rc.input)


def _passthrough(cfg: dict, rc: RunContext) -> NodeResult:
    return NodeResult(cfg["output"])


def _num(v: Any, side: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        try:
            return float(v)
        except (TypeError, ValueError):
            raise NodeError(f"condition: {side} value {v!r} is not a number") from None
    return float(v)


def _condition(cfg: dict, rc: RunContext) -> NodeResult:
    left, op, right = cfg["left"], cfg["op"], cfg.get("right")
    if op in ("gt", "gte", "lt", "lte"):
        a, b = _num(left, "left"), _num(right, "right")
        ok = {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    elif op in ("eq", "ne"):
        ok = (left == right) == (op == "eq")
    elif op in ("contains", "not_contains"):
        if not isinstance(left, (str, list, dict)):
            raise NodeError(f"condition: '{op}' needs text, a list or an object on the left, got {type(left).__name__}")
        ok = (right in left) == (op == "contains")
    elif op in ("exists", "not_exists"):
        ok = (left is not None) == (op == "exists")
    else:  # empty / not_empty
        ok = (left in (None, "", [], {})) == (op == "empty")
    return NodeResult({"result": ok}, branch="true" if ok else "false")


def _ai(cfg: dict, rc: RunContext) -> NodeResult:
    prompt = cfg["prompt"] if isinstance(cfg["prompt"], str) else json.dumps(cfg["prompt"], ensure_ascii=False)
    try:
        text = rc.provider.complete(cfg.get("system") or AI_SYSTEM, prompt)
    except LLMError as e:
        raise NodeError(f"model unavailable: {e}") from e
    return NodeResult({"text": text}, detail={"model": rc.provider.name})


def _skill(cfg: dict, rc: RunContext) -> NodeResult:
    data = cfg.get("input")
    if not isinstance(data, dict):
        raise NodeError(f"Skill input must be an object, got {type(data).__name__}")
    try:
        v = runner.runnable_version(rc.s, cfg["skill"], cfg.get("version"))
        r = runner.execute(v, data, rc.provider)
    except (runner.SkillNotFound, runner.SkillNotRunnable) as e:
        raise NodeError(str(e)) from e
    except runner.SkillInputInvalid as e:
        raise NodeError(f"input does not match the Skill's input_schema: {e.errors[:3]}") from e
    except runner.SandboxDown as e:
        raise NodeError(f"sandbox unavailable: {e}") from e
    detail = {"skill": f"{cfg['skill']}@{v.version}", "kind": v.kind, "status": v.status, "skill_ms": r.duration_ms}
    if r.model:
        detail["model"] = r.model
    if r.status != "completed":
        raise NodeError(f"{cfg['skill']}@{v.version} failed: {r.error}")
    return NodeResult(r.output, detail=detail)


def _http(cfg: dict, rc: RunContext) -> NodeResult:
    from app.workflows.validation import allowlisted_hosts
    url = cfg["url"]
    host = (urlsplit(url).hostname or "").lower()
    allowed = host in allowlisted_hosts()
    mock = cfg.get("mock_response")
    if rc.mode == "test" and mock is not None and not allowed:
        status = mock.get("status", 200)
        if status >= 400:
            raise NodeError(f"MOCKED response: HTTP {status}")
        return NodeResult({"status": status, "body": mock.get("body")}, mocked=True,
                          detail={"mocked": True, "note": "MOCKED: no network request was made"})
    if not allowed:  # checked again at run time: the allowlist may have changed since validation
        raise NodeError(f"{host or url} is not on WORKFLOW_HTTP_ALLOWLIST")
    try:
        with httpx.Client(timeout=settings.workflow_http_timeout_s, follow_redirects=False) as c:
            with c.stream(cfg["method"], url, headers=cfg.get("headers") or {},
                          json=cfg.get("body") if cfg.get("body") is not None else None) as r:
                raw = b""
                for chunk in r.iter_bytes():
                    raw += chunk
                    if len(raw) > settings.workflow_node_output_bytes:
                        raise NodeError(f"response larger than {settings.workflow_node_output_bytes} bytes")
                status, ctype = r.status_code, r.headers.get("content-type", "")
    except httpx.TimeoutException as e:
        raise NodeError(f"{host}: timed out after {settings.workflow_http_timeout_s:.0f}s") from e
    except httpx.HTTPError as e:
        raise NodeError(f"{host}: {e.__class__.__name__}") from e
    text = raw.decode("utf-8", errors="replace")
    body: Any = text
    if "json" in ctype:
        try:
            body = json.loads(text)
        except ValueError:
            pass
    if 300 <= status < 400:
        # never followed: the target may be outside the allowlist (e.g. a cloud metadata address)
        raise NodeError(f"{host}: HTTP {status} redirect not followed (only allowlisted URLs are called)")
    if status >= 400:
        raise NodeError(f"{host}: HTTP {status}")
    return NodeResult({"status": status, "body": body}, detail={"host": host, "status": status})


def _database(cfg: dict, rc: RunContext) -> NodeResult:
    ns = "test" if rc.mode == "test" else "live"
    base = select(WorkflowRecord).where(WorkflowRecord.workflow_id == rc.workflow_id, WorkflowRecord.namespace == ns,
                                        WorkflowRecord.collection == cfg["collection"])
    op = cfg["operation"]
    if op == "list":
        rows = list(rc.s.scalars(base.order_by(WorkflowRecord.created_at).limit(MAX_LIST)))
        return NodeResult({"items": [{"key": r.key, "value": r.value} for r in rows], "count": len(rows)},
                          detail={"namespace": ns})
    key = cfg.get("key")
    if not isinstance(key, (str, int)) or str(key) == "":
        raise NodeError(f"database: the key resolved to {key!r}; it must be text or a number")
    key = str(key)[:200]
    row = rc.s.scalar(base.where(WorkflowRecord.key == key))
    if op == "get":
        return NodeResult({"found": row is not None, "value": row.value if row else None}, detail={"namespace": ns})
    if op == "delete":
        if row is not None:
            rc.s.delete(row)
        return NodeResult({"deleted": row is not None}, detail={"namespace": ns})
    if len(json.dumps(cfg.get("value"), default=str)) > settings.workflow_node_output_bytes:
        raise NodeError("database: value too large")
    created = row is None
    if row is None:
        rc.s.add(WorkflowRecord(workflow_id=rc.workflow_id, namespace=ns, collection=cfg["collection"], key=key,
                                value=cfg.get("value")))
        try:
            rc.s.flush()
        except IntegrityError:
            # a concurrent execution inserted the same key first: this put becomes an update of that record
            rc.s.rollback()
            row = rc.s.scalar(base.where(WorkflowRecord.key == key))
            row.value, created = cfg.get("value"), False
    else:
        row.value = cfg.get("value")
    return NodeResult({"saved": True, "key": key, "created": created}, detail={"namespace": ns})


def _notify(cfg: dict, rc: RunContext) -> NodeResult:
    n = WorkflowNotification(workflow_id=rc.workflow_id, execution_id=rc.execution_id, mode=rc.mode,
                             recipient=str(cfg["recipient"])[:200], message=str(cfg["message"])[:4000])
    rc.s.add(n)
    rc.s.flush()
    return NodeResult({"notification_id": n.id, "recipient": n.recipient, "channel": "in_app"})


EXECUTORS = {"trigger": _trigger, "transform": _passthrough, "output": _passthrough, "condition": _condition,
             "ai": _ai, "skill": _skill, "http": _http, "database": _database, "notify": _notify}
