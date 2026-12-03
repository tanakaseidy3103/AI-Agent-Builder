"""References inside node configuration: "{{input.a.b}}", "{{nodes.<id>.output.items.0.name}}", "{{nodes.<id>.error}}".

Resolution walks dictionaries and lists along the dotted path. Nothing is evaluated: there are no operators, calls or
expressions, so a reference cannot run code. A string that is exactly one reference keeps the referenced value's type;
references inside longer text are rendered as text (JSON for non-strings).
"""
import json
import re
from typing import Any

REF = re.compile(r"\{\{\s*([A-Za-z_][\w\-]*(?:\.[\w\-]+)*)\s*\}\}")


class RefError(ValueError):
    pass


def refs_in(value: Any) -> list[str]:
    """Every reference path in a configuration value (recursively)."""
    out: list[str] = []
    if isinstance(value, str):
        out += REF.findall(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            out += refs_in(k) + refs_in(v)
    elif isinstance(value, list):
        for v in value:
            out += refs_in(v)
    return out


def node_of(path: str) -> str | None:
    """'nodes.validate.output.x' -> 'validate'; None for 'input...' paths."""
    parts = path.split(".")
    return parts[1] if parts[0] == "nodes" and len(parts) > 1 else None


def lookup(path: str, ctx: dict) -> Any:
    parts = path.split(".")
    if parts[0] not in ("input", "nodes"):
        raise RefError(f"unknown reference root '{parts[0]}' in {{{{{path}}}}} (use input.… or nodes.<id>.…)")
    cur: Any = ctx
    for i, p in enumerate(parts):
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        elif isinstance(cur, list) and p.isdigit() and int(p) < len(cur):
            cur = cur[int(p)]
        else:
            raise RefError(f"{{{{{path}}}}}: '{'.'.join(parts[:i + 1])}' does not exist")
    return cur


def resolve(value: Any, ctx: dict) -> Any:
    if isinstance(value, str):
        whole = REF.fullmatch(value.strip())
        if whole:
            return lookup(whole.group(1), ctx)
        return REF.sub(lambda m: _text(lookup(m.group(1), ctx)), value)
    if isinstance(value, dict):
        return {resolve(k, ctx) if isinstance(k, str) else k: resolve(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, ctx) for v in value]
    return value


def _text(v: Any) -> str:
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
