"""Workflow definition validation: deterministic, never executes anything."""
import pytest

from app.config import settings
from app.workflows import refs
from app.workflows.validation import validate
from tests.fixtures import SPEC_INSTR
from tests.test_pipeline import _run, sbx  # noqa: F401  (fixture)


def wf(*nodes, edges=()):
    return {"nodes": [{"id": "start", "type": "trigger"}, *nodes],
            "edges": [{"id": f"e{i}", "source": s, "target": t, **({"source_handle": h} if h else {})}
                      for i, (s, t, h) in enumerate(edges)]}


def failed(report):
    return [c["message"] for c in report["checks"] if c["status"] == "fail"]


SIMPLE = wf({"id": "shape", "type": "transform", "config": {"output": {"name": "{{input.name}}"}}},
            {"id": "done", "type": "output", "config": {"output": "{{nodes.shape.output}}"}},
            edges=[("start", "shape", None), ("shape", "done", None)])


def test_a_simple_valid_workflow():
    r, d = validate(SIMPLE)
    assert r["status"] == "valid" and d is not None, failed(r)
    assert r["layers"] == {"static": "pass", "security": "pass", "execution": "not_run", "approval": "not_approved"}
    assert r["runnable"] == {"test": True, "run": True}


@pytest.mark.parametrize("raw, fragment", [
    ({"nodes": [{"id": "start", "type": "launch_missiles"}]}, "type"),
    ({"nodes": [{"id": "Start!", "type": "trigger"}]}, "id"),
    ({"nodes": [{"id": "start", "type": "trigger", "surprise": 1}]}, "surprise"),
    ({"nodes": [{"id": "start", "type": "trigger"}, {"id": "s", "type": "skill", "config": {}}]}, "skill"),
    ({"nodes": "not a list"}, "nodes"),
    ({"nodes": [{"id": f"n{i}", "type": "trigger"} for i in range(51)]}, "nodes"),
])
def test_malformed_definitions_are_rejected_with_the_offending_field(raw, fragment):
    r, d = validate(raw)
    assert d is None and r["status"] == "invalid" and r["layers"]["static"] == "fail"
    assert any(fragment in m for m in failed(r)), failed(r)


def test_cycles_are_rejected_which_is_what_prevents_infinite_execution():
    raw = wf({"id": "a", "type": "transform", "config": {"output": {}}},
             {"id": "b", "type": "transform", "config": {"output": {}}},
             edges=[("start", "a", None), ("a", "b", None), ("b", "a", None)])
    r, _ = validate(raw)
    assert any("cycle" in m for m in failed(r))


def test_graph_shape_rules():
    two_triggers = {"nodes": [{"id": "t1", "type": "trigger"}, {"id": "t2", "type": "trigger"}], "edges": []}
    assert any("exactly one trigger" in m for m in failed(validate(two_triggers)[0]))
    island = wf({"id": "lonely", "type": "transform", "config": {"output": {}}})
    assert any("not connected to the trigger: lonely" in m for m in failed(validate(island)[0]))
    into_trigger = wf({"id": "a", "type": "transform", "config": {"output": {}}}, edges=[("start", "a", None), ("a", "start", None)])
    assert any("cannot have incoming" in m for m in failed(validate(into_trigger)[0]))
    dangling = wf(edges=[("start", "ghost", None)])
    assert any("unknown node" in m for m in failed(validate(dangling)[0]))
    after_output = wf({"id": "o", "type": "output", "config": {"output": 1}}, {"id": "x", "type": "transform", "config": {"output": 1}},
                      edges=[("start", "o", None), ("o", "x", None)])
    assert any("end of a path" in m for m in failed(validate(after_output)[0]))


def test_condition_branches_and_handles():
    cond = {"id": "big", "type": "condition", "config": {"left": "{{input.total}}", "op": "gt", "right": 100}}
    no_branch = wf(cond, {"id": "x", "type": "transform", "config": {"output": 1}}, edges=[("start", "big", None), ("big", "x", None)])
    msgs = failed(validate(no_branch)[0])
    assert any("must be labelled 'true' or 'false'" in m for m in msgs) and any("no 'true' or 'false' branch" in m for m in msgs)
    wrong = wf({"id": "a", "type": "transform", "config": {"output": 1}}, {"id": "b", "type": "transform", "config": {"output": 1}},
               edges=[("start", "a", None), ("a", "b", "true")])
    assert any("is not a condition" in m for m in failed(validate(wrong)[0]))
    ok = wf(cond, {"id": "y", "type": "output", "config": {"output": "big"}}, {"id": "n", "type": "output", "config": {"output": "small"}},
            edges=[("start", "big", None), ("big", "y", "true"), ("big", "n", "false")])
    assert validate(ok)[0]["status"] == "valid"


def test_references_must_point_to_earlier_nodes_or_the_input():
    later = wf({"id": "a", "type": "transform", "config": {"output": "{{nodes.b.output}}"}},
               {"id": "b", "type": "transform", "config": {"output": 1}}, edges=[("start", "a", None), ("a", "b", None)])
    assert any("does not run before it" in m for m in failed(validate(later)[0]))
    ghost = wf({"id": "a", "type": "transform", "config": {"output": "{{nodes.nope.output}}"}}, edges=[("start", "a", None)])
    assert any("does not exist" in m for m in failed(validate(ghost)[0]))
    root = wf({"id": "a", "type": "transform", "config": {"output": "{{env.SECRET}}"}}, edges=[("start", "a", None)])
    assert any("unknown reference" in m for m in failed(validate(root)[0]))
    field = wf({"id": "a", "type": "transform", "config": {"output": 1}},
               {"id": "b", "type": "transform", "config": {"output": "{{nodes.a.config}}"}}, edges=[("start", "a", None), ("a", "b", None)])
    assert any("use nodes.<id>.output" in m for m in failed(validate(field)[0]))


def test_references_are_resolved_by_path_never_evaluated():
    ctx = {"input": {"items": [{"n": 2}], "name": "Ana"}, "nodes": {}}
    assert refs.resolve("{{input.items.0.n}}", ctx) == 2                       # whole reference keeps its type
    assert refs.resolve("Hi {{input.name}} ({{input.items.0.n}})", ctx) == "Hi Ana (2)"
    assert refs.refs_in("{{__import__('os').system('x')}}") == []                # not a path: never a reference
    with pytest.raises(refs.RefError, match="does not exist"):
        refs.resolve("{{input.missing}}", ctx)


def test_network_access_needs_the_allowlist_and_mocks_are_test_only(monkeypatch):
    def http(url, **extra):
        return wf({"id": "call", "type": "http", "config": {"url": url, **extra}}, edges=[("start", "call", None)])
    r, _ = validate(http("https://api.example.com/orders"))
    assert r["status"] == "invalid" and r["layers"]["security"] == "fail"
    r, _ = validate(http("https://api.example.com/orders", mock_response={"status": 200, "body": {"ok": True}}))
    assert r["status"] == "valid" and r["runnable"] == {"test": True, "run": False}
    monkeypatch.setattr(settings, "workflow_http_allowlist", "api.example.com")
    r, _ = validate(http("https://api.example.com/orders/{{input.id}}"))
    assert r["runnable"] == {"test": True, "run": True}
    for bad in ("ftp://api.example.com/x", "https://{{input.host}}/x", "https://user@api.example.com/x"):
        assert validate(http(bad))[0]["status"] == "invalid", bad
    r, _ = validate(http("https://api.example.com/x", headers={"Authorization": "Bearer abc"}))
    assert any("credentials must not be stored" in m for m in failed(r))


def test_unsupported_triggers_and_incomplete_database_nodes():
    hook = {"nodes": [{"id": "start", "type": "trigger", "config": {"kind": "webhook"}}], "edges": []}
    assert any("not implemented" in m for m in failed(validate(hook)[0]))
    put = wf({"id": "save", "type": "database", "config": {"operation": "put", "collection": "orders"}}, edges=[("start", "save", None)])
    msgs = failed(validate(put)[0])
    assert any("needs a key" in m for m in msgs) and any("needs a value" in m for m in msgs)


def test_skill_nodes_are_checked_against_the_stored_skill(factory, fake, sbx):  # noqa: F811
    fake.responses = [SPEC_INSTR]
    _run(factory, fake)
    required = SPEC_INSTR["input_schema"]["required"]

    def skill(**cfg):
        return wf({"id": "write", "type": "skill", "config": cfg}, edges=[("start", "write", None)])
    with factory() as s:
        assert any("does not exist" in m for m in failed(validate(skill(skill="nope"), s)[0]))
        assert any("no runnable version" in m for m in failed(validate(skill(skill="commit-message-writer", version="9.9.9"), s)[0]))
        r, _ = validate(skill(skill="commit-message-writer", input={}), s)
        assert any(f"misses required {required}" in m for m in failed(r))
        r, _ = validate(skill(skill="commit-message-writer", version="0.1.0", input={k: "{{input.x}}" for k in required}), s)
        assert r["status"] == "valid", failed(r)
        assert any(c["id"] == "security.model" and c["status"] == "warn" for c in r["checks"])  # instruction Skill
