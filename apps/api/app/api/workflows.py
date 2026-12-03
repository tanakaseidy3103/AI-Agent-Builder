"""Workflow Studio API (local-only, like the rest of /studio). Documented in docs/workflows.md."""
import json
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import require_local
from app.config import settings
from app.db import get_session, get_session_factory
from app.llm import LLMProvider, get_provider
from app.models import (Workflow, WorkflowExecution, WorkflowNodeExecution, WorkflowNotification, WorkflowRecord,
                        WorkflowVersion, audit, now)
from app.workflows import engine
from app.workflows.schema import CATALOG, NOT_IMPLEMENTED
from app.workflows.validation import allowlisted_hosts, validate

router = APIRouter(prefix="/studio", tags=["workflows"], dependencies=[Depends(require_local)])
MAX_DEFINITION_BYTES = 200_000


class WorkflowIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    definition: dict
    source: Literal["manual", "ai", "import"] = "manual"
    prompt: str | None = Field(default=None, max_length=4000)
    note: str | None = Field(default=None, max_length=200)


class VersionIn(BaseModel):
    definition: dict
    source: Literal["manual", "ai", "import"] = "manual"
    prompt: str | None = Field(default=None, max_length=4000)
    note: str | None = Field(default=None, max_length=200)


class RenameIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)


class DefinitionIn(BaseModel):
    definition: dict


class ExecuteIn(BaseModel):
    input: dict = Field(default_factory=dict)
    mode: Literal["test", "run"] = "test"
    version: int | None = Field(default=None, ge=1)


def _size_ok(definition: dict) -> None:
    if len(json.dumps(definition, default=str)) > MAX_DEFINITION_BYTES:
        raise HTTPException(413, f"workflow definition larger than {MAX_DEFINITION_BYTES} bytes")


def _get(s: Session, wid: str) -> Workflow:
    w = s.get(Workflow, wid)
    if w is None:
        raise HTTPException(404, "workflow not found")
    return w


def _get_version(s: Session, w: Workflow, n: int | None) -> WorkflowVersion:
    if not w.versions:
        raise HTTPException(404, "workflow has no versions")
    if n is None:
        return w.versions[-1]
    for v in w.versions:
        if v.version == n:
            return v
    raise HTTPException(404, f"version {n} not found")


def _layers(s: Session, v: WorkflowVersion) -> dict:
    """The stored report plus what happened since: the latest TEST execution and the human approval."""
    report = dict(v.report)
    last = s.scalar(select(WorkflowExecution).where(WorkflowExecution.workflow_version_id == v.id,
                                                   WorkflowExecution.mode == "test",
                                                   WorkflowExecution.status.in_(("completed", "failed")))
                    .order_by(WorkflowExecution.created_at.desc()).limit(1))
    report["layers"] = {**report.get("layers", {}),
                        "execution": "not_run" if last is None else ("passed" if last.status == "completed" else "failed"),
                        "approval": "approved" if v.approved_at else "not_approved"}
    return report


def _version_out(s: Session, v: WorkflowVersion, full: bool = True) -> dict:
    out = {"id": v.id, "workflow_id": v.workflow_id, "version": v.version, "status": v.status, "source": v.source,
           "note": v.note, "approved_at": v.approved_at, "created_at": v.created_at}
    if full:
        out |= {"definition": v.definition, "report": _layers(s, v), "prompt": v.prompt}
    return out


def _execution_out(s: Session, ex: WorkflowExecution, nodes: bool = False) -> dict:
    v = s.get(WorkflowVersion, ex.workflow_version_id)
    w = s.get(Workflow, ex.workflow_id)
    out = {"id": ex.id, "workflow_id": ex.workflow_id, "workflow_name": w.name if w else None,
           "version": v.version if v else None, "mode": ex.mode, "status": ex.status, "input": ex.input,
           "output": ex.output, "error": ex.error, "cancel_requested": ex.cancel_requested, "retry_of": ex.retry_of,
           "created_at": ex.created_at, "started_at": ex.started_at, "finished_at": ex.finished_at,
           "duration_ms": ex.duration_ms}
    if nodes:
        rows = s.scalars(select(WorkflowNodeExecution).where(WorkflowNodeExecution.execution_id == ex.id)
                         .order_by(WorkflowNodeExecution.seq))
        out["nodes"] = [{"node_id": r.node_id, "type": r.node_type, "status": r.status, "input": r.input,
                         "output": r.output, "error": r.error, "mocked": r.mocked, "detail": r.detail,
                         "started_at": r.started_at, "duration_ms": r.duration_ms} for r in rows]
        out["notifications"] = [{"id": n.id, "recipient": n.recipient, "message": n.message} for n in s.scalars(
            select(WorkflowNotification).where(WorkflowNotification.execution_id == ex.id))]
    return out


def _workflow_out(s: Session, w: Workflow) -> dict:
    latest = w.versions[-1] if w.versions else None
    last = s.scalar(select(WorkflowExecution).where(WorkflowExecution.workflow_id == w.id)
                    .order_by(WorkflowExecution.created_at.desc()).limit(1))
    return {"id": w.id, "name": w.name, "description": w.description, "created_at": w.created_at,
            "updated_at": w.updated_at, "versions": len(w.versions),
            "latest": _version_out(s, latest, full=False) if latest else None,
            "last_execution": {"id": last.id, "status": last.status, "mode": last.mode, "created_at": last.created_at}
            if last else None}


def new_version(s: Session, w: Workflow, definition: dict, source: str, prompt: str | None, note: str | None) -> WorkflowVersion:
    """Validate and store the next immutable version. A concurrent save of the same workflow takes the next number."""
    _size_ok(definition)
    report, _ = validate(definition, s)
    for _ in range(10):  # each round of a race stores one of the colliding saves: N concurrent saves need N-1 retries
        n = (s.scalar(select(func.max(WorkflowVersion.version)).where(WorkflowVersion.workflow_id == w.id)) or 0) + 1
        v = WorkflowVersion(workflow_id=w.id, version=n, definition=definition, status=report["status"], report=report,
                            source=source, prompt=prompt, note=note)
        s.add(v)
        try:
            s.flush()
        except IntegrityError:
            s.rollback()
            continue
        w.updated_at = now()
        audit(s, "workflow.version.created", v.id, workflow=w.id, version=n, status=v.status, source=source)
        return v
    raise HTTPException(409, "could not store the version: too many concurrent saves of this workflow")


@router.get("/workflows/catalog")
def catalog() -> dict:
    return {"nodes": CATALOG, "not_implemented": NOT_IMPLEMENTED, "http_allowlist": sorted(allowlisted_hosts()),
            "limits": {"timeout_s": settings.workflow_timeout_s, "node_output_bytes": settings.workflow_node_output_bytes,
                       "concurrent_runs": settings.max_concurrent_workflow_runs}}


class GenerateIn(BaseModel):
    prompt: str = Field(min_length=10, max_length=4000)
    model: str | None = Field(default=None, max_length=200)


@router.post("/workflows/generate")
def generate_draft(body: GenerateIn, s: Session = Depends(get_session), provider: LLMProvider = Depends(get_provider)) -> dict:
    """AI draft for review. Nothing is saved; `report.status` says whether the draft is valid as it stands."""
    from app.api.studio import _provider_for  # same rule as Skill generation: only installed models
    from app.llm import LLMError
    from app.workflows import generator
    provider = _provider_for(body.model, provider)
    try:
        out = generator.generate(provider, body.prompt.strip(), s)
    except LLMError as e:
        raise HTTPException(503, f"model unavailable: {e}") from e
    except generator.GenerationFailed as e:
        raise HTTPException(422, f"{e}. Try again, rephrase the request, or build the workflow by hand.") from e
    audit(s, "workflow.generated", None, model=provider.name, valid=out["report"]["status"] == "valid",
          repaired=out["repaired"])
    s.commit()
    return out


class ImportIn(BaseModel):
    document: dict


NATIVE_FORMAT = "aab-workflow"


@router.post("/workflows/import")
def import_document(body: ImportIn, s: Session = Depends(get_session)) -> dict:
    """A native export (format aab-workflow) or an n8n workflow JSON -> draft + report. Nothing is saved."""
    from app.workflows import n8n
    from app.workflows.generator import layout
    doc = body.document
    _size_ok(doc)
    if doc.get("format") == NATIVE_FORMAT:
        if doc.get("format_version") != 1 or not isinstance(doc.get("definition"), dict):
            raise HTTPException(422, "unsupported aab-workflow document (expected format_version 1 with a definition)")
        out = {"source_format": NATIVE_FORMAT, "name": str(doc.get("name") or "Imported workflow")[:120],
               "description": str(doc.get("description") or "")[:2000], "definition": doc["definition"],
               "mapped": [], "warnings": [], "unmapped": []}
    else:
        try:
            out = {"source_format": "n8n", "description": "Imported from n8n", **n8n.import_workflow(doc)}
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not any("position" in nd for nd in out["definition"]["nodes"]):
            out["definition"] = layout(out["definition"])
    out["report"] = validate(out["definition"], s)[0]
    out["saved"] = False
    audit(s, "workflow.imported", None, format=out["source_format"], unmapped=len(out["unmapped"]))
    s.commit()
    return out


@router.get("/workflows/{wid}/versions/{n}/export/{fmt}")
def export_version(wid: str, n: int, fmt: Literal["native", "n8n"], s: Session = Depends(get_session)) -> dict:
    """native: re-importable document. n8n: best-effort n8n JSON + warnings (never contains credentials)."""
    from app.workflows import n8n
    w = _get(s, wid)
    v = _get_version(s, w, n)
    audit(s, "workflow.exported", v.id, format=fmt)
    s.commit()
    if fmt == "native":
        return {"document": {"format": NATIVE_FORMAT, "format_version": 1, "name": w.name, "description": w.description,
                             "version": v.version, "definition": v.definition}, "warnings": []}
    out = n8n.export_workflow(w.name, v.definition)
    return {"document": out["workflow"], "warnings": out["warnings"]}


@router.post("/workflows/validate")
def validate_definition(body: DefinitionIn, s: Session = Depends(get_session)) -> dict:
    _size_ok(body.definition)
    return validate(body.definition, s)[0]


@router.get("/workflows")
def list_workflows(s: Session = Depends(get_session)) -> list[dict]:
    return [_workflow_out(s, w) for w in s.scalars(select(Workflow).order_by(Workflow.updated_at.desc()))]


@router.get("/workflow-stats")
def stats(s: Session = Depends(get_session)) -> dict:
    """Counts for the dashboard, computed from stored rows only."""
    by_status = dict(s.execute(select(WorkflowExecution.status, func.count()).group_by(WorkflowExecution.status)).all())
    latest = [w.versions[-1] for w in s.scalars(select(Workflow)) if w.versions]
    return {"workflows": len(latest), "valid": sum(v.status == "valid" for v in latest),
            "invalid": sum(v.status == "invalid" for v in latest), "approved": sum(v.approved_at is not None for v in latest),
            "executions": by_status, "executions_total": sum(by_status.values())}


@router.post("/workflows", status_code=201)
def create_workflow(body: WorkflowIn, s: Session = Depends(get_session)) -> dict:
    w = Workflow(name=body.name.strip(), description=body.description.strip())
    s.add(w)
    s.flush()
    audit(s, "workflow.created", w.id, name=w.name)
    v = new_version(s, w, body.definition, body.source, body.prompt, body.note)
    s.commit()
    return {**_workflow_out(s, w), "version": _version_out(s, v)}


@router.get("/workflows/{wid}")
def get_workflow(wid: str, s: Session = Depends(get_session)) -> dict:
    w = _get(s, wid)
    return {**_workflow_out(s, w), "history": [_version_out(s, v, full=False) for v in reversed(w.versions)],
            "version": _version_out(s, w.versions[-1]) if w.versions else None}


@router.patch("/workflows/{wid}")
def rename(wid: str, body: RenameIn, s: Session = Depends(get_session)) -> dict:
    w = _get(s, wid)
    if body.name is not None:
        w.name = body.name.strip()
    if body.description is not None:
        w.description = body.description.strip()
    audit(s, "workflow.renamed", w.id, name=w.name)
    s.commit()
    return _workflow_out(s, w)


@router.delete("/workflows/{wid}", status_code=204)
def delete_workflow(wid: str, s: Session = Depends(get_session)) -> Response:
    w = _get(s, wid)
    if s.scalar(select(func.count()).select_from(WorkflowExecution).where(
            WorkflowExecution.workflow_id == wid, WorkflowExecution.status.in_(engine.ACTIVE))):
        raise HTTPException(409, "the workflow has a queued or running execution; cancel it first")
    ex_ids = list(s.scalars(select(WorkflowExecution.id).where(WorkflowExecution.workflow_id == wid)))
    if ex_ids:
        s.execute(delete(WorkflowNodeExecution).where(WorkflowNodeExecution.execution_id.in_(ex_ids)))
    for model in (WorkflowNotification, WorkflowRecord, WorkflowExecution, WorkflowVersion):
        s.execute(delete(model).where(model.workflow_id == wid))
    audit(s, "workflow.deleted", wid, name=w.name, versions=len(w.versions), executions=len(ex_ids))
    s.delete(w)
    s.commit()
    return Response(status_code=204)


@router.post("/workflows/{wid}/versions", status_code=201)
def save_version(wid: str, body: VersionIn, s: Session = Depends(get_session)) -> dict:
    w = _get(s, wid)
    v = new_version(s, w, body.definition, body.source, body.prompt, body.note)
    s.commit()
    return _version_out(s, v)


@router.get("/workflows/{wid}/versions/{n}")
def get_version(wid: str, n: int, s: Session = Depends(get_session)) -> dict:
    return _version_out(s, _get_version(s, _get(s, wid), n))


@router.post("/workflows/{wid}/versions/{n}/approve")
def approve(wid: str, n: int, s: Session = Depends(get_session)) -> dict:
    v = _get_version(s, _get(s, wid), n)
    report, _ = validate(v.definition, s)  # approve what is valid NOW, not what was valid when it was saved
    if report["status"] != "valid":
        raise HTTPException(409, {"message": "only a valid version can be approved", "report": report})
    if not report["runnable"]["run"]:
        raise HTTPException(409, {"message": "this version only works with MOCKED responses; it cannot be approved "
                                             "for production runs", "report": report})
    v.approved_at = v.approved_at or now()
    audit(s, "workflow.version.approved", v.id, workflow=wid, version=n)
    s.commit()
    return _version_out(s, v)


@router.post("/workflows/{wid}/duplicate", status_code=201)
def duplicate(wid: str, s: Session = Depends(get_session)) -> dict:
    src = _get(s, wid)
    if not src.versions:
        raise HTTPException(409, "nothing to duplicate")
    w = Workflow(name=f"Copy of {src.name}"[:120], description=src.description)
    s.add(w)
    s.flush()
    v = new_version(s, w, src.versions[-1].definition, "manual", None, f"duplicated from {src.name} v{src.versions[-1].version}")
    v.source = "duplicate"
    audit(s, "workflow.duplicated", w.id, source=wid)
    s.commit()
    return {**_workflow_out(s, w), "version": _version_out(s, v)}


def _start(s: Session, bg: BackgroundTasks, factory, provider, v: WorkflowVersion, data: dict, mode: str,
           retry_of: str | None = None) -> WorkflowExecution:
    if len(json.dumps(data, default=str)) > settings.max_run_input_bytes:
        raise HTTPException(413, "input too large")
    report, _ = validate(v.definition, s)  # Skills may have changed status since this version was saved
    if report["status"] != "valid":
        raise HTTPException(409, {"message": f"version {v.version} is not valid now; fix it and save a new version",
                                  "report": report})
    if mode == "run":
        if v.approved_at is None:
            raise HTTPException(409, f"version {v.version} is not approved: production runs need a human approval "
                                     "(test runs do not)")
        if not report["runnable"]["run"]:
            raise HTTPException(409, "this version depends on MOCKED responses and can only run as a test")
    active = s.scalar(select(func.count()).select_from(WorkflowExecution).where(WorkflowExecution.status.in_(engine.ACTIVE)))
    if active >= settings.max_concurrent_workflow_runs:
        raise HTTPException(429, f"{active} workflow execution(s) already queued or running; try again shortly",
                            headers={"Retry-After": "10"})
    ex = engine.create_execution(s, v, data, mode, retry_of)
    s.commit()
    bg.add_task(engine.run_execution, ex.id, factory, provider)
    return ex


@router.post("/workflows/{wid}/executions", status_code=202)
def execute(wid: str, body: ExecuteIn, bg: BackgroundTasks, s: Session = Depends(get_session),
            factory: Callable[[], Session] = Depends(get_session_factory),
            provider: LLMProvider = Depends(get_provider)) -> dict:
    v = _get_version(s, _get(s, wid), body.version)
    return _execution_out(s, _start(s, bg, factory, provider, v, body.input, body.mode))


@router.get("/workflows/{wid}/executions")
def workflow_executions(wid: str, limit: int = Query(50, ge=1, le=200), s: Session = Depends(get_session)) -> list[dict]:
    _get(s, wid)
    return [_execution_out(s, ex) for ex in s.scalars(select(WorkflowExecution).where(WorkflowExecution.workflow_id == wid)
                                                       .order_by(WorkflowExecution.created_at.desc()).limit(limit))]


@router.get("/executions")
def executions(status: str | None = Query(None, max_length=16), limit: int = Query(50, ge=1, le=200),
               s: Session = Depends(get_session)) -> list[dict]:
    q = select(WorkflowExecution)
    if status:
        q = q.where(WorkflowExecution.status == status)
    return [_execution_out(s, ex) for ex in s.scalars(q.order_by(WorkflowExecution.created_at.desc()).limit(limit))]


def _get_execution(s: Session, eid: str) -> WorkflowExecution:
    ex = s.get(WorkflowExecution, eid)
    if ex is None:
        raise HTTPException(404, "execution not found")
    return ex


@router.get("/executions/{eid}")
def get_execution(eid: str, s: Session = Depends(get_session)) -> dict:
    return _execution_out(s, _get_execution(s, eid), nodes=True)


@router.post("/executions/{eid}/cancel")
def cancel(eid: str, s: Session = Depends(get_session)) -> dict:
    ex = _get_execution(s, eid)
    if ex.status not in engine.ACTIVE:
        raise HTTPException(409, f"execution is already {ex.status}")
    ex.cancel_requested = True
    audit(s, "workflow.execution.cancel_requested", ex.id)
    s.commit()
    return _execution_out(s, ex)


@router.post("/executions/{eid}/retry", status_code=202)
def retry(eid: str, bg: BackgroundTasks, s: Session = Depends(get_session),
          factory: Callable[[], Session] = Depends(get_session_factory),
          provider: LLMProvider = Depends(get_provider)) -> dict:
    ex = _get_execution(s, eid)
    if ex.status not in ("failed", "cancelled"):
        raise HTTPException(409, f"only failed or cancelled executions can be retried (this one is {ex.status})")
    v = s.get(WorkflowVersion, ex.workflow_version_id)
    return _execution_out(s, _start(s, bg, factory, provider, v, ex.input, ex.mode, retry_of=ex.id))


@router.get("/notifications")
def notifications(unread: bool = False, limit: int = Query(50, ge=1, le=200), s: Session = Depends(get_session)) -> list[dict]:
    q = select(WorkflowNotification)
    if unread:
        q = q.where(WorkflowNotification.read_at.is_(None))
    return [{"id": n.id, "workflow_id": n.workflow_id, "execution_id": n.execution_id, "mode": n.mode,
             "recipient": n.recipient, "message": n.message, "created_at": n.created_at, "read_at": n.read_at}
            for n in s.scalars(q.order_by(WorkflowNotification.created_at.desc()).limit(limit))]


@router.post("/notifications/{nid}/read")
def mark_read(nid: str, s: Session = Depends(get_session)) -> dict:
    n = s.get(WorkflowNotification, nid)
    if n is None:
        raise HTTPException(404, "notification not found")
    n.read_at = n.read_at or now()
    s.commit()
    return {"id": n.id, "read_at": n.read_at}
