"""Running a stored Skill version: the ONE execution path shared by the public /v1 API and workflow Skill nodes.

Code Skills run only in the Docker sandbox (never in this process) and only when `verified`; instruction Skills are
sent to the model with SKILL.md as the system prompt and need at least `validated`. Input is checked against the
Skill's input_schema before anything runs, and a code Skill's output must match its output_schema.
"""
import json
import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import LLMError, LLMProvider
from app.models import Skill, SkillVersion
from app.skills import sandbox, storage
from app.skills.jsonschema_lite import validate as schema_validate
from app.skills.package import Manifest, instructions_body

# Code Skills must pass sandbox tests; instruction-only Skills cannot be tested that way.
RUNNABLE = {"code": {"verified"}, "instructions": {"validated", "verified"}}


class SkillNotFound(LookupError):
    pass


class SkillNotRunnable(PermissionError):
    pass


class SkillInputInvalid(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("input does not match input_schema")
        self.errors = errors


class SandboxDown(RuntimeError):
    pass


@dataclass
class RunResult:
    status: str  # completed | failed
    output: dict | None
    error: str | None
    duration_ms: int
    model: str | None = None  # the model that answered an instruction Skill; None for sandboxed code


def runnable_version(s: Session, slug: str, version: str | None = None) -> SkillVersion:
    """Newest runnable version of `slug` (or exactly `version`). Raises SkillNotFound / SkillNotRunnable."""
    sk = s.scalar(select(Skill).where(Skill.slug == slug))
    if sk is None:
        raise SkillNotFound(f"skill '{slug}' not found")
    candidates = [v for v in reversed(sk.versions) if v.status in RUNNABLE[v.kind]]
    # A slug owned by a human-written reference Skill only ever serves reference versions. Databases created before
    # the 2026-12 fix can hold generated versions under such a slug; they must not displace the reference.
    if any(v.manifest.get("origin") == "reference" for v in sk.versions):
        candidates = [v for v in candidates if v.manifest.get("origin") == "reference"]
    if version:
        candidates = [v for v in candidates if v.version == version]
    if not candidates:
        raise SkillNotRunnable(f"no runnable version of '{slug}'" + (f" @{version}" if version else "")
                               + " (code Skills must be verified; instruction Skills validated)")
    return candidates[0]


def check_input(v: SkillVersion, data: dict) -> list[str]:
    return schema_validate(Manifest.model_validate(v.manifest).input_schema, data)


def execute(v: SkillVersion, data: dict, provider: LLMProvider) -> RunResult:
    """Run one version on `data`. Raises SkillNotRunnable, SkillInputInvalid or SandboxDown; any other failure of the
    Skill itself is returned as status=failed with a message."""
    if v.status not in RUNNABLE[v.kind]:
        raise SkillNotRunnable(f"{v.manifest.get('id')}@{v.version} is {v.status}; "
                               "code Skills must be verified, instruction Skills validated")
    m = Manifest.model_validate(v.manifest)
    errors = schema_validate(m.input_schema, data)
    if errors:
        raise SkillInputInvalid(errors)
    t0, output, error, model = time.monotonic(), None, None, None
    files = storage.read_package(v.storage_key)
    if m.kind == "code":
        try:
            r = sandbox.run_entrypoint(files, m.execution.entrypoint, data, m.execution.timeout_seconds, m.execution.memory_mb)
        except sandbox.SandboxUnavailable as e:
            raise SandboxDown(str(e)) from e
        if r.ok and r.data.get("ok"):
            output = r.data["output"]
            bad = schema_validate(m.output_schema, output)
            if bad:  # a verified Skill still must honour its contract at run time
                output, error = None, f"output does not match output_schema: {bad[:3]}"
        else:
            error = r.error or r.data.get("error", "execution failed")
    else:
        model = provider.name
        try:
            output = {"text": provider.complete(instructions_body(files["SKILL.md"]),
                                                f"Input (JSON):\n{json.dumps(data, ensure_ascii=False)}")}
        except LLMError as e:
            error = f"model unavailable: {e}"
    return RunResult("completed" if error is None else "failed", output, error,
                     int((time.monotonic() - t0) * 1000), model)
