"""Workflow Studio API: lifecycle, versions, approval, executions, permission boundaries and limits."""
from app.config import settings
from app.models import AuditEvent, SkillVersion, WorkflowExecution, WorkflowRecord
from tests.fixtures import SPEC_INSTR
from tests.test_api import _generate
from tests.test_workflow_validation import SIMPLE, wf

ORDER_FLOW = wf({"id": "save", "type": "database", "config": {"operation": "put", "collection": "orders", "key": "{{input.id}}",
                                                              "value": "{{input}}"}},
                {"id": "big", "type": "condition", "config": {"left": "{{input.total}}", "op": "gte", "right": 100}},
                {"id": "tell", "type": "notify", "config": {"recipient": "sales", "message": "Big order {{input.id}}"}},
                {"id": "done", "type": "output", "config": {"output": {"saved": "{{nodes.save.output.key}}"}}},
                edges=[("start", "save", None), ("save", "big", None), ("big", "tell", "true"), ("big", "done", "false"),
                       ("tell", "done", None)])


def create(client, definition=ORDER_FLOW, name="Orders"):
    r = client.post("/studio/workflows", json={"name": name, "definition": definition})
    assert r.status_code == 201, r.text
    return r.json()


def run(client, wid, data=None, mode="test", **extra):
    r = client.post(f"/studio/workflows/{wid}/executions", json={"input": data or {}, "mode": mode, **extra})
    return r, (client.get(f"/studio/executions/{r.json()['id']}").json() if r.status_code == 202 else None)


def test_create_save_versions_and_history_are_immutable(client):
    w = create(client)
    assert w["version"]["version"] == 1 and w["version"]["status"] == "valid"
    assert w["version"]["report"]["layers"] == {"static": "pass", "security": "pass", "execution": "not_run", "approval": "not_approved"}
    v2 = client.post(f"/studio/workflows/{w['id']}/versions", json={"definition": SIMPLE, "note": "simpler"}).json()
    assert (v2["version"], v2["note"]) == (2, "simpler")
    detail = client.get(f"/studio/workflows/{w['id']}").json()
    assert [h["version"] for h in detail["history"]] == [2, 1] and detail["version"]["definition"] == SIMPLE
    assert client.get(f"/studio/workflows/{w['id']}/versions/1").json()["definition"] == ORDER_FLOW  # unchanged
    assert [x["id"] for x in client.get("/studio/workflows").json()] == [w["id"]]
    assert client.patch(f"/studio/workflows/{w['id']}", json={"name": "Orders v2"}).json()["name"] == "Orders v2"


def test_invalid_definitions_are_stored_as_invalid_versions_and_cannot_run(client):
    w = create(client, wf({"id": "a", "type": "transform", "config": {"output": "{{nodes.ghost.output}}"}}, edges=[("start", "a", None)]))
    assert w["version"]["status"] == "invalid"
    r, _ = run(client, w["id"])
    assert r.status_code == 409 and r.json()["detail"]["report"]["status"] == "invalid"
    r = client.post("/studio/workflows/validate", json={"definition": {"nodes": [{"id": "x", "type": "nope"}]}})
    assert r.status_code == 200 and r.json()["status"] == "invalid"
    assert client.post("/studio/workflows", json={"name": "x", "definition": "not an object"}).status_code == 422
    assert client.post("/studio/workflows", json={"name": "", "definition": SIMPLE}).status_code == 422
    big = {"nodes": [{"id": "start", "type": "trigger", "label": "x" * 80}] * 1, "edges": [], "padding": "x" * 210_000}
    assert client.post("/studio/workflows/validate", json={"definition": big}).status_code == 413


def test_test_run_then_approval_then_production_run(client, factory):
    w = create(client)
    r, ex = run(client, w["id"], {"id": "A1", "total": 150})
    assert r.status_code == 202 and ex["status"] == "completed", ex["error"]
    assert ex["output"] == {"saved": "A1"} and ex["mode"] == "test"
    assert [n["node_id"] for n in ex["nodes"]] == ["start", "save", "big", "tell", "done"]
    assert ex["notifications"][0]["message"] == "Big order A1"
    assert client.get(f"/studio/workflows/{w['id']}").json()["version"]["report"]["layers"]["execution"] == "passed"
    r, _ = run(client, w["id"], {"id": "A2", "total": 1}, mode="run")
    assert r.status_code == 409 and "not approved" in r.json()["detail"]
    approved = client.post(f"/studio/workflows/{w['id']}/versions/1/approve").json()
    assert approved["approved_at"] and approved["report"]["layers"]["approval"] == "approved"
    r, ex = run(client, w["id"], {"id": "A2", "total": 1}, mode="run")
    assert ex["status"] == "completed" and ex["mode"] == "run"
    with factory() as s:
        assert {(x.namespace, x.key) for x in s.query(WorkflowRecord)} == {("test", "A1"), ("live", "A2")}
    notes = client.get("/studio/notifications").json()
    assert len(notes) == 1 and client.post(f"/studio/notifications/{notes[0]['id']}/read").json()["read_at"]
    assert client.get("/studio/notifications?unread=true").json() == []


def test_mocked_only_versions_cannot_be_approved(client):
    w = create(client, wf({"id": "get", "type": "http", "config": {"url": "https://api.example.com/x",
                                                                   "mock_response": {"body": {"ok": True}}}}, edges=[("start", "get", None)]))
    _, ex = run(client, w["id"])
    assert ex["status"] == "completed" and ex["nodes"][1]["mocked"] is True
    r = client.post(f"/studio/workflows/{w['id']}/versions/1/approve")
    assert r.status_code == 409 and "MOCKED" in r.json()["detail"]["message"]


def test_a_skill_that_lost_its_status_blocks_execution(client, fake, factory):
    vid = _generate(client, fake, [SPEC_INSTR], "Write commit messages from diffs")
    w = create(client, wf({"id": "write", "type": "skill", "config": {"skill": "commit-message-writer", "version": "0.1.0",
                                                                     "input": {"task": "{{input.task}}"}}},
                          edges=[("start", "write", None)]))
    assert w["version"]["status"] == "valid"
    fake.responses = ["feat: login"]
    _, ex = run(client, w["id"], {"task": "login"})
    assert ex["output"] == {"text": "feat: login"} and ex["nodes"][1]["detail"]["skill"] == "commit-message-writer@0.1.0"
    with factory() as s:
        s.get(SkillVersion, vid).status = "validation_failed"
        s.commit()
    r, _ = run(client, w["id"], {"task": "login"})
    assert r.status_code == 409 and "not valid now" in r.json()["detail"]["message"]


def test_failed_execution_retry_cancel_and_concurrency_limit(client, factory, monkeypatch):
    w = create(client)
    _, failed = run(client, w["id"], {"total": 1})  # no id: the database key reference fails
    assert failed["status"] == "failed" and "input.id" in failed["error"]
    assert client.post(f"/studio/executions/{failed['id']}/cancel").status_code == 409
    r = client.post(f"/studio/executions/{failed['id']}/retry")
    assert r.status_code == 202 and r.json()["retry_of"] == failed["id"]
    done = client.get(f"/studio/executions/{r.json()['id']}").json()
    assert done["status"] == "failed"  # same input, same honest failure
    _, ok = run(client, w["id"], {"id": "A", "total": 1})
    assert client.post(f"/studio/executions/{ok['id']}/retry").status_code == 409
    monkeypatch.setattr(settings, "max_concurrent_workflow_runs", 1)
    with factory() as s:
        s.query(WorkflowExecution).filter_by(id=ok["id"]).update({"status": "running"})
        s.commit()
    r, _ = run(client, w["id"], {"id": "B", "total": 1})
    assert r.status_code == 429
    assert client.post(f"/studio/executions/{ok['id']}/cancel").json()["cancel_requested"] is True
    assert client.delete(f"/studio/workflows/{w['id']}").status_code == 409  # active execution
    with factory() as s:
        s.query(WorkflowExecution).filter_by(id=ok["id"]).update({"status": "cancelled"})
        s.commit()
    assert client.delete(f"/studio/workflows/{w['id']}").status_code == 204
    assert client.get(f"/studio/workflows/{w['id']}").status_code == 404
    assert client.get(f"/studio/executions/{ok['id']}").status_code == 404


def test_duplicate_stats_lists_and_audit(client, factory):
    w = create(client)
    copy = client.post(f"/studio/workflows/{w['id']}/duplicate").json()
    assert copy["name"] == "Copy of Orders" and copy["version"]["definition"] == ORDER_FLOW and copy["version"]["source"] == "duplicate"
    run(client, w["id"], {"id": "A", "total": 1})
    run(client, w["id"], {"total": 1})
    st = client.get("/studio/workflow-stats").json()
    assert (st["workflows"], st["valid"], st["executions"], st["executions_total"]) == (2, 2, {"completed": 1, "failed": 1}, 2)
    assert len(client.get("/studio/executions?status=failed").json()) == 1
    assert len(client.get(f"/studio/workflows/{w['id']}/executions").json()) == 2
    with factory() as s:
        actions = {a.action for a in s.query(AuditEvent)}
    assert {"workflow.created", "workflow.version.created", "workflow.duplicated", "workflow.execution.queued",
            "workflow.execution.completed", "workflow.execution.failed"} <= actions


def test_not_found_and_catalog(client):
    for path in ("/studio/workflows/nope", "/studio/workflows/nope/versions/1", "/studio/executions/nope"):
        assert client.get(path).status_code == 404, path
    w = create(client)
    assert client.get(f"/studio/workflows/{w['id']}/versions/9").status_code == 404
    cat = client.get("/studio/workflows/catalog").json()
    assert {n["type"] for n in cat["nodes"]} == {"trigger", "skill", "ai", "transform", "condition", "http", "database",
                                                 "notify", "output"} and "loop" in cat["not_implemented"]


def test_workflow_routes_are_local_only_and_refuse_other_sites(client):
    assert client.get("/studio/workflows", headers={"origin": "https://evil.example"}).status_code == 403
    assert client.post("/studio/workflows", json={"name": "x", "definition": SIMPLE},
                       headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.get("/studio/workflows", headers={"host": "evil.example"}).status_code == 400
    from fastapi import HTTPException, Request
    import pytest
    from app.auth import require_local
    with pytest.raises(HTTPException) as e:
        require_local(Request({"type": "http", "client": ("203.0.113.5", 1), "headers": []}))
    assert e.value.status_code == 403
