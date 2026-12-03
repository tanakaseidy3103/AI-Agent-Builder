"""Workflow runtime.

Lifecycle: queued -> running -> completed | failed | cancelled. Nodes run one at a time in topological order (the
graph is acyclic by validation, so execution always terminates). A node runs when at least one incoming connection is
taken: a normal connection when its source completed, a 'true'/'false' connection when the condition chose that
branch, an 'error' connection when its source failed. Nodes with no taken connection are recorded as skipped. A failed
node without an error connection fails the execution. Every node result is committed as soon as it exists, so the
history and the UI show progress, and nothing is reported that did not happen.

Limits: settings.workflow_timeout_s for the whole execution (checked before each node), each node's own limits (Skill
sandbox time/memory, HTTP timeout, model timeout), and settings.workflow_node_output_bytes per node output.
Cancellation is cooperative: it is checked before each node, so a node that is already running finishes first.
"""
import json
import logging
import time
from collections import defaultdict
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.llm import LLMProvider
from app.models import WorkflowExecution, WorkflowNodeExecution, WorkflowVersion, audit, now
from app.workflows import refs
from app.workflows.nodes import NodeError, RunContext, run_node
from app.workflows.schema import Definition
from app.workflows.validation import topo_order

log = logging.getLogger(__name__)
ACTIVE = ("queued", "running")


def create_execution(s: Session, v: WorkflowVersion, data: dict, mode: str, retry_of: str | None = None) -> WorkflowExecution:
    ex = WorkflowExecution(workflow_id=v.workflow_id, workflow_version_id=v.id, mode=mode, status="queued", input=data,
                           retry_of=retry_of, cancel_requested=False)
    s.add(ex)
    s.flush()
    audit(s, "workflow.execution.queued", ex.id, workflow=v.workflow_id, version=v.version, mode=mode)
    return ex


def run_execution(execution_id: str, session_factory: Callable[[], Session], provider: LLMProvider) -> None:
    with session_factory() as s:
        ex = s.get(WorkflowExecution, execution_id)
        if ex is None or ex.status != "queued":
            return
        if ex.cancel_requested:
            _finish(s, ex, "cancelled", None, "cancelled before it started")
            return
        ex.status, ex.started_at = "running", now()
        s.commit()
        t0 = time.monotonic()
        try:
            status, output, error = _run(s, ex, provider, t0)
        except Exception as e:  # noqa: BLE001  never leave an execution 'running'
            s.rollback()
            log.exception("workflow execution %s crashed", execution_id)
            ex = s.get(WorkflowExecution, execution_id)
            status, output, error = "failed", None, f"internal error ({type(e).__name__}); details are in the server log"
        _finish(s, ex, status, output, error, int((time.monotonic() - t0) * 1000))


def _finish(s: Session, ex: WorkflowExecution, status: str, output, error: str | None, ms: int = 0) -> None:
    ex.status, ex.output, ex.error, ex.finished_at, ex.duration_ms = status, output, error, now(), ms
    audit(s, f"workflow.execution.{status}", ex.id, workflow=ex.workflow_id, mode=ex.mode)
    s.commit()


def _run(s: Session, ex: WorkflowExecution, provider: LLMProvider, t0: float):
    v = s.get(WorkflowVersion, ex.workflow_version_id)
    d = Definition.model_validate(v.definition)
    order = topo_order(d)
    if order is None:  # validation refuses cycles; never trust a stored definition blindly
        return "failed", None, "the workflow has a cycle"
    by_id = {n.id: n for n in d.nodes}
    incoming = defaultdict(list)
    for e in d.edges:
        incoming[e.target].append(e)
    has_error_edge = {e.source for e in d.edges if e.source_handle == "error"}
    state: dict[str, str] = {}
    branch: dict[str, str] = {}
    ctx = {"input": ex.input, "nodes": {}}
    rc = RunContext(s, provider, ex.workflow_id, ex.id, ex.mode, ex.input)

    def taken(e) -> bool:
        st = state.get(e.source)
        if e.source_handle == "error":
            return st == "failed"
        if st != "completed":
            return False
        if by_id[e.source].type == "condition":
            return e.source_handle == branch.get(e.source)
        return e.source_handle is None

    for seq, nid in enumerate(order):
        s.refresh(ex)
        if ex.cancel_requested:
            return "cancelled", None, "cancelled by the user"
        if time.monotonic() - t0 > settings.workflow_timeout_s:
            return "failed", None, f"workflow timed out after {settings.workflow_timeout_s} s (before node '{nid}')"
        node = by_id[nid]
        if node.type != "trigger" and not any(taken(e) for e in incoming[nid]):
            state[nid] = "skipped"
            ctx["nodes"][nid] = {"status": "skipped", "output": None, "error": None}
            s.add(WorkflowNodeExecution(execution_id=ex.id, seq=seq, node_id=nid, node_type=node.type, status="skipped",
                                        mocked=False, detail={"reason": "no incoming connection was taken"}))
            s.commit()
            continue
        started, n0 = now(), time.monotonic()
        cfg, result, error = None, None, None
        try:
            cfg = refs.resolve(node.config.model_dump(), ctx)
            result = run_node(node.type, cfg, rc)
            if len(json.dumps(result.output, default=str)) > settings.workflow_node_output_bytes:
                raise NodeError(f"output larger than {settings.workflow_node_output_bytes} bytes")
        except (NodeError, refs.RefError) as e:
            error = str(e)
        rec = WorkflowNodeExecution(execution_id=ex.id, seq=seq, node_id=nid, node_type=node.type,
                                    status="failed" if error else "completed", input=_safe(cfg), started_at=started,
                                    output=None if error else result.output, error=error,
                                    mocked=bool(result and result.mocked), detail=result.detail if result else {},
                                    duration_ms=int((time.monotonic() - n0) * 1000))
        s.add(rec)
        s.commit()
        if error:
            state[nid] = "failed"
            ctx["nodes"][nid] = {"status": "failed", "output": None, "error": error}
            if nid not in has_error_edge:
                return "failed", None, f"node '{nid}' failed: {error}"
            continue
        state[nid] = "completed"
        if result.branch:
            branch[nid] = result.branch
        ctx["nodes"][nid] = {"status": "completed", "output": result.output, "error": None}

    outputs = {n.id: ctx["nodes"][n.id]["output"] for n in d.nodes if n.type == "output" and state.get(n.id) == "completed"}
    if len(outputs) == 1:
        return "completed", next(iter(outputs.values())), None
    if outputs:
        return "completed", outputs, None
    last = [nid for nid in order if state.get(nid) == "completed"]
    return "completed", ctx["nodes"][last[-1]]["output"] if last else None, None


def _safe(cfg):
    """Resolved configuration as stored in the history (bounded)."""
    if cfg is None:
        return None
    text = json.dumps(cfg, default=str)
    return cfg if len(text) <= settings.workflow_node_output_bytes else {"truncated": text[:2000]}


def fail_interrupted_executions(s: Session) -> int:
    """Executions run inside the API process; after a restart nothing will finish them."""
    stale = list(s.scalars(select(WorkflowExecution).where(WorkflowExecution.status.in_(ACTIVE))))
    for ex in stale:
        ex.status, ex.finished_at = "failed", now()
        ex.error = "interrupted: the API restarted while this execution was queued or running. Retry it."
        audit(s, "workflow.execution.interrupted", ex.id)
    s.commit()
    return len(stale)
