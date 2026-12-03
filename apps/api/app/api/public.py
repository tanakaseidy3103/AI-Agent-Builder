"""Public developer API (/v1). Requires an API key. Execution is isolated from this process (app.skills.runner)."""
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_api_key
from app.config import settings
from app.db import get_session
from app.llm import LLMProvider, get_provider
from app.models import ApiKey, ExecutionLog, Skill, SkillVersion, audit
from app.skills import runner
from app.skills.runner import RUNNABLE  # noqa: F401  (re-exported: the runnable-status policy lives in the runner)

router = APIRouter(prefix="/v1", tags=["public"])


class RunIn(BaseModel):
    input: dict
    version: str | None = None


def _runnable_version(s: Session, slug: str, version: str | None) -> SkillVersion:
    try:
        return runner.runnable_version(s, slug, version)
    except runner.SkillNotFound as e:
        raise HTTPException(404, str(e)) from e
    except runner.SkillNotRunnable as e:
        raise HTTPException(409, str(e)) from e


def _public(v: SkillVersion) -> dict:
    m = v.manifest
    return {"slug": m["id"], "name": m["name"], "description": m["description"], "version": v.version,
            "kind": v.kind, "status": v.status, "input_schema": m["input_schema"], "output_schema": m["output_schema"],
            "permissions": m.get("permissions", [])}


@router.get("/skills")
def list_skills(_: ApiKey = Depends(require_api_key), s: Session = Depends(get_session)) -> list[dict]:
    out = []
    for sk in s.scalars(select(Skill).order_by(Skill.slug)):
        try:
            out.append(_public(_runnable_version(s, sk.slug, None)))
        except HTTPException:
            continue
    return out


@router.get("/skills/{slug}")
def get_skill(slug: str, version: str | None = None, _: ApiKey = Depends(require_api_key),
              s: Session = Depends(get_session)) -> dict:
    return _public(_runnable_version(s, slug, version))


@router.post("/skills/{slug}/run")
def run_skill(slug: str, body: RunIn, key: ApiKey = Depends(require_api_key), s: Session = Depends(get_session),
              provider: LLMProvider = Depends(get_provider)) -> dict:
    if len(json.dumps(body.input)) > settings.max_run_input_bytes:
        raise HTTPException(413, "input too large")
    v = _runnable_version(s, slug, body.version)
    try:
        r = runner.execute(v, body.input, provider)
    except runner.SkillInputInvalid as e:
        raise HTTPException(422, {"message": "input does not match input_schema", "errors": e.errors}) from e
    except runner.SandboxDown as e:
        raise HTTPException(503, f"sandbox unavailable: {e}") from e
    log = ExecutionLog(skill_version_id=v.id, api_key_id=key.id, status=r.status, output=r.output, error=r.error,
                       duration_ms=r.duration_ms)
    s.add(log)
    s.flush()
    audit(s, "skill.run", v.id, run_id=log.id, status=r.status, api_key_prefix=key.prefix)
    s.commit()
    return {"run_id": log.id, "status": r.status, "skill": slug, "version": v.version,
            "output": r.output, "error": r.error, "duration_ms": log.duration_ms}


@router.get("/runs/{run_id}")
def get_run(run_id: str, key: ApiKey = Depends(require_api_key), s: Session = Depends(get_session)) -> dict:
    log = s.get(ExecutionLog, run_id)
    if log is None or log.api_key_id != key.id:  # a key only sees its own runs
        raise HTTPException(404, "run not found")
    return {"run_id": log.id, "status": log.status, "output": log.output, "error": log.error,
            "duration_ms": log.duration_ms, "created_at": log.created_at}
