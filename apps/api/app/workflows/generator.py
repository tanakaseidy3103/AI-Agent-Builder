"""Natural language -> workflow DRAFT. The model proposes; the deterministic validator decides.

The draft is never saved here: the user reviews and edits it, then saves it as a version. When the model's draft is
invalid, it gets one repair round with the exact validation failures; if it is still invalid, the draft and its report
are returned so the user can fix it by hand or regenerate.
"""
import json
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import LLMError, LLMProvider
from app.models import Skill
from app.skills import runner
from app.workflows.schema import CATALOG, NOT_IMPLEMENTED
from app.workflows.validation import allowlisted_hosts, topo_order, validate
from app.workflows.schema import Definition

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"}, "description": {"type": "string"}, "explanation": {"type": "string"},
        "definition": {"type": "object", "properties": {
            "nodes": {"type": "array", "items": {"type": "object", "properties": {
                "id": {"type": "string"}, "type": {"type": "string", "enum": [n["type"] for n in CATALOG]},
                "label": {"type": "string"}, "config": {"type": "object"}}, "required": ["id", "type", "config"]}},
            "edges": {"type": "array", "items": {"type": "object", "properties": {
                "id": {"type": "string"}, "source": {"type": "string"}, "target": {"type": "string"},
                "source_handle": {"type": ["string", "null"], "enum": ["true", "false", "error", None]}},
                "required": ["id", "source", "target"]}}},
            "required": ["nodes", "edges"]},
    },
    "required": ["name", "explanation", "definition"],
}

CONFIGS = """Node configuration (exact keys; nothing else is accepted):
- trigger: {"kind": "manual", "input_schema": <optional JSON Schema of the run input>}
- skill: {"skill": "<slug from the list below>", "version": "<its version>", "input": {<fields the Skill requires>}}
- ai: {"prompt": "<text with references>", "system": <optional text>}  -> output {"text"}
- transform: {"output": <object built from references>}
- condition: {"left": <value or reference>, "op": "eq|ne|gt|gte|lt|lte|contains|not_contains|exists|not_exists|empty|not_empty", "right": <value>}
- http: {"method": "GET|POST|PUT|PATCH|DELETE", "url": "https://host/path", "body": <optional>, "mock_response": {"status": 200, "body": <example>}}
- database: {"operation": "put|get|list|delete", "collection": "<lowercase name>", "key": <reference>, "value": <object, for put>}
- notify: {"channel": "in_app", "recipient": "<who>", "message": "<text with references>"}
- output: {"output": <the workflow's result>}"""

SYSTEM = """You turn a business automation request into a workflow for AI Agent Builder. Return JSON only:
{"name", "description", "explanation", "definition": {"nodes": [...], "edges": [...]}}.
Rules:
- Exactly one node of type "trigger" with id "start" and kind "manual". Every other node is reachable from it.
- Node ids: lowercase letters, digits and underscores, starting with a letter (e.g. "validate_customer").
- Data flows through references only: {{input.<field>}} is the run input, {{nodes.<id>.output.<field>}} is the output of
  a node that runs EARLIER on the same path. No code, no expressions, no loops (the graph must be acyclic).
- A condition has two outgoing edges with source_handle "true" and "false". Other edges have source_handle null, or
  "error" to handle that node's failure.
- Use "skill" nodes only with the Skills listed below, with their exact slug and version, and give every required input.
- Use "http" only for external APIs; always include a realistic mock_response (it is used in test runs).
  Never put credentials in headers.
- Finish with an "output" node. Keep it small: only the steps the request needs.
- "explanation": 2-5 sentences for the user describing the trigger, each step and the branches, and any assumption.
""" + CONFIGS


def available_skills(s: Session) -> list[dict]:
    out = []
    for sk in s.scalars(select(Skill).order_by(Skill.slug)):
        try:
            v = runner.runnable_version(s, sk.slug)
        except (runner.SkillNotFound, runner.SkillNotRunnable):
            continue
        schema = v.manifest.get("input_schema") or {}
        out.append({"slug": sk.slug, "version": v.version, "kind": v.kind, "description": v.manifest.get("description", "")[:200],
                    "required_input": schema.get("required", []),
                    "input_fields": sorted((schema.get("properties") or {}).keys())[:12]})
    return out[:40]


def _context(s: Session) -> str:
    skills = available_skills(s)
    hosts = sorted(allowlisted_hosts())
    return ("Available Skills (runnable now):\n" + (json.dumps(skills, ensure_ascii=False) if skills else "none") +
            f"\nHTTP hosts that production runs may call: {hosts or 'none (http nodes can only run as tests, with their mock)'}"
            f"\nNot implemented, do not use: {', '.join(NOT_IMPLEMENTED)}")


def layout(definition: dict) -> dict:
    """Left-to-right positions by depth, so a generated or imported graph is readable in the editor."""
    try:
        d = Definition.model_validate(definition)
    except Exception:  # noqa: BLE001  invalid drafts keep whatever positions they have
        return definition
    order = topo_order(d) or [n.id for n in d.nodes]
    depth: dict[str, int] = {}
    parents = defaultdict(list)
    for e in d.edges:
        parents[e.target].append(e.source)
    for nid in order:
        depth[nid] = max((depth.get(p, 0) + 1 for p in parents[nid]), default=0)
    rows: dict[int, int] = defaultdict(int)
    pos = {}
    for nid in order:
        col = depth[nid]
        pos[nid] = {"x": 60 + col * 260, "y": 60 + rows[col] * 140}
        rows[col] += 1
    for n in definition["nodes"]:
        n["position"] = pos.get(n["id"], {"x": 0, "y": 0})
    return definition


class GenerationFailed(ValueError):
    pass


def _clean(draft: dict) -> dict:
    d = draft.get("definition")
    if not isinstance(d, dict) or not isinstance(d.get("nodes"), list):
        raise GenerationFailed("the model returned no workflow definition (missing definition.nodes)")
    d.setdefault("edges", [])
    d["format_version"] = 1
    for n in d["nodes"]:
        if isinstance(n, dict):
            n.pop("position", None)
            n.setdefault("label", "")
            if n.get("type") == "trigger":
                n.setdefault("config", {"kind": "manual"})
    for e in d["edges"]:
        if isinstance(e, dict) and e.get("source_handle") in ("", "null", "default"):
            e["source_handle"] = None
    return d


def generate(provider: LLMProvider, prompt: str, s: Session) -> dict:
    """Raises LLMError (model unavailable) or GenerationFailed (no usable draft)."""
    user = f"Automation request:\n{prompt}\n\n{_context(s)}"
    draft = provider.complete_json(SYSTEM, user, DRAFT_SCHEMA)
    definition = _clean(draft)
    report, _ = validate(definition, s)
    repaired = False
    if report["status"] != "valid":
        problems = "\n".join(f"- {c['message']}" for c in report["checks"] if c["status"] == "fail")
        try:
            fixed = provider.complete_json(SYSTEM, f"{user}\n\nYour previous workflow:\n{json.dumps(draft, ensure_ascii=False)}"
                                           f"\n\nIt failed validation:\n{problems}\nReturn the corrected full JSON.", DRAFT_SCHEMA)
            fixed_def = _clean(fixed)
        except (LLMError, GenerationFailed):
            fixed = None
        if fixed is not None:
            draft, definition, repaired = fixed, fixed_def, True
            report, _ = validate(definition, s)
    return {"name": str(draft.get("name") or "Generated workflow")[:120],
            "description": str(draft.get("description") or "")[:2000],
            "explanation": str(draft.get("explanation") or "")[:4000],
            "definition": layout(definition), "report": report, "repaired": repaired,
            "model": provider.name, "saved": False}
