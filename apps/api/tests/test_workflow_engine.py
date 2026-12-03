"""Workflow runtime: ordering, branches, error routes, Skills, HTTP, records, notifications, cancellation, limits.
LLM = FakeProvider. HTTP nodes call a REAL local HTTP server (threaded http.server on 127.0.0.1)."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.config import settings
from app.llm import FakeProvider, LLMError
from app.models import (Workflow, WorkflowExecution, WorkflowNodeExecution, WorkflowNotification, WorkflowRecord,
                        WorkflowVersion)
from app.workflows import engine
from app.workflows.validation import validate
from tests.fixtures import CODE_RESPONSES, SPEC_INSTR
from tests.test_pipeline import _run, sbx  # noqa: F401  (fixture)
from tests.test_runner import _fake_entrypoint
from tests.test_workflow_validation import wf


def store(factory, raw: dict) -> str:
    report, _ = validate(raw)
    with factory() as s:
        w = Workflow(name="t", description="")
        s.add(w)
        s.flush()
        v = WorkflowVersion(workflow_id=w.id, version=1, definition=raw, status=report["status"], report=report)
        s.add(v)
        s.commit()
        return v.id


def execute(factory, version_id, data=None, mode="test", provider=None):
    with factory() as s:
        ex = engine.create_execution(s, s.get(WorkflowVersion, version_id), data or {}, mode)
        s.commit()
        eid = ex.id
    engine.run_execution(eid, factory, provider or FakeProvider([]))
    with factory() as s:
        ex = s.get(WorkflowExecution, eid)
        nodes = {n.node_id: n for n in s.query(WorkflowNodeExecution).filter_by(execution_id=eid)}
        return ex, nodes


ORDER = wf({"id": "check", "type": "condition", "config": {"left": "{{input.total}}", "op": "gt", "right": 100}},
           {"id": "big", "type": "transform", "config": {"output": {"tier": "big", "customer": "{{input.customer}}"}}},
           {"id": "small", "type": "transform", "config": {"output": {"tier": "small"}}},
           {"id": "done", "type": "output", "config": {"output": {"result": "{{nodes.big.output}}", "label": "Order of {{input.customer}}"}}},
           edges=[("start", "check", None), ("check", "big", "true"), ("check", "small", "false"), ("big", "done", None)])


def test_nodes_run_in_order_and_only_the_chosen_branch_runs(factory):
    ex, nodes = execute(factory, store(factory, ORDER), {"total": 250, "customer": "Ana"})
    assert ex.status == "completed", ex.error
    assert ex.output == {"result": {"tier": "big", "customer": "Ana"}, "label": "Order of Ana"}
    assert {k: n.status for k, n in nodes.items()} == {"start": "completed", "check": "completed", "big": "completed",
                                                       "small": "skipped", "done": "completed"}
    assert [n.node_id for n in sorted(nodes.values(), key=lambda n: n.seq)][:2] == ["start", "check"]
    assert nodes["check"].output == {"result": True} and nodes["big"].input == {"output": {"tier": "big", "customer": "Ana"}}
    ex, nodes = execute(factory, store(factory, ORDER), {"total": 5, "customer": "Bo"})
    assert nodes["big"].status == "skipped" and nodes["small"].status == "completed"
    assert nodes["done"].status == "skipped" and ex.status == "completed" and ex.output == {"tier": "small"}


def test_a_failing_node_fails_the_execution_and_later_nodes_do_not_run(factory):
    ex, nodes = execute(factory, store(factory, ORDER), {"total": "lots", "customer": "Ana"})
    assert ex.status == "failed" and "node 'check' failed" in ex.error and "not a number" in ex.error
    assert set(nodes) == {"start", "check"} and nodes["check"].status == "failed"


def test_error_connection_routes_the_failure_and_the_run_completes(factory):
    raw = wf({"id": "check", "type": "condition", "config": {"left": "{{input.total}}", "op": "gt", "right": 1}},
             {"id": "ok", "type": "output", "config": {"output": "fine"}},
             {"id": "handle", "type": "output", "config": {"output": {"problem": "{{nodes.check.error}}"}}},
             edges=[("start", "check", None), ("check", "ok", "true"), ("check", "handle", "error")])
    ex, nodes = execute(factory, store(factory, raw), {"total": "x"})
    assert ex.status == "completed" and "not a number" in ex.output["problem"]
    assert nodes["check"].status == "failed" and nodes["ok"].status == "skipped"


def test_missing_reference_and_trigger_input_schema_fail_clearly(factory):
    ex, _ = execute(factory, store(factory, ORDER), {"customer": "no total"})
    assert ex.status == "failed" and "input.total" in ex.error and "does not exist" in ex.error
    raw = {"nodes": [{"id": "start", "type": "trigger", "config": {"input_schema": {
        "type": "object", "properties": {"email": {"type": "string"}}, "required": ["email"]}}}], "edges": []}
    ex, _ = execute(factory, store(factory, raw), {"name": "x"})
    assert ex.status == "failed" and "input_schema" in ex.error


def test_ai_node_uses_the_provider_and_reports_the_model(factory):
    raw = wf({"id": "sum", "type": "ai", "config": {"prompt": "Summarize order {{input.id}}"}}, edges=[("start", "sum", None)])
    fake = FakeProvider(["Order 7: 2 items"])
    ex, nodes = execute(factory, store(factory, raw), {"id": 7}, provider=fake)
    assert ex.output == {"text": "Order 7: 2 items"} and nodes["sum"].detail == {"model": "fake"}
    assert fake.calls[0][1] == "Summarize order 7"
    ex, _ = execute(factory, store(factory, raw), {"id": 7}, provider=FakeProvider([LLMError("connection refused")]))
    assert ex.status == "failed" and "model unavailable" in ex.error


def test_skill_nodes_respect_the_run_policy_and_record_the_version(factory, fake, sbx, monkeypatch):  # noqa: F811
    _fake_entrypoint(monkeypatch)
    fake.responses = list(CODE_RESPONSES)
    _, v = _run(factory, fake)  # verified code Skill react-performance-analyzer
    raw = wf({"id": "scan", "type": "skill", "config": {"skill": v.manifest["id"], "version": v.version,
                                                        "input": {"files": "{{input.files}}"}}},
             {"id": "done", "type": "output", "config": {"output": {"issues": "{{nodes.scan.output.count}}"}}},
             edges=[("start", "scan", None), ("scan", "done", None)])
    ex, nodes = execute(factory, store(factory, raw), {"files": {"A.tsx": "<b onClick={() => x()} />"}})
    assert ex.status == "completed" and ex.output == {"issues": 1}
    assert nodes["scan"].detail["skill"] == f"{v.manifest['id']}@{v.version}" and nodes["scan"].detail["status"] == "verified"
    ex, _ = execute(factory, store(factory, raw), {"files": "not an object"})
    assert ex.status == "failed" and "input_schema" in ex.error
    with factory() as s:
        s.get(type(v), v.id).status = "validated"  # no longer verified: must not run
        s.commit()
    ex, _ = execute(factory, store(factory, raw), {"files": {}})
    assert ex.status == "failed" and "no runnable version" in ex.error


def test_instruction_skill_node(factory, fake, sbx):  # noqa: F811
    fake.responses = [SPEC_INSTR]
    _run(factory, fake)
    raw = wf({"id": "write", "type": "skill", "config": {"skill": "commit-message-writer", "input": {"task": "{{input.task}}"}}},
             edges=[("start", "write", None)])
    ex, nodes = execute(factory, store(factory, raw), {"task": "add login"}, provider=FakeProvider(["feat: add login"]))
    assert ex.output == {"text": "feat: add login"} and nodes["write"].detail["model"] == "fake"


@pytest.fixture
def http_server():
    hits = []

    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype="application/json", extra=None):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("content-type", ctype)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            hits.append(self.path)
            if self.path.startswith("/orders/"):
                self._send(200, {"id": self.path.rsplit("/", 1)[1], "status": "paid"})
            elif self.path == "/redirect":
                self._send(302, b"", "text/plain", {"location": "http://169.254.169.254/latest/meta-data"})
            elif self.path == "/huge":
                self._send(200, b"x" * (settings.workflow_node_output_bytes + 10), "text/plain")
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("content-length", 0))
            hits.append((self.path, json.loads(self.rfile.read(n) or b"null")))
            self._send(201, {"created": True})

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", hits
    srv.shutdown()


def test_http_node_real_request_to_an_allowlisted_host(factory, http_server, monkeypatch):
    base, hits = http_server
    monkeypatch.setattr(settings, "workflow_http_allowlist", "127.0.0.1")
    raw = wf({"id": "get", "type": "http", "config": {"url": base + "/orders/{{input.id}}"}},
             {"id": "post", "type": "http", "config": {"method": "POST", "url": base + "/notes", "body": {"order": "{{nodes.get.output.body.id}}"}}},
             edges=[("start", "get", None), ("get", "post", None)])
    ex, nodes = execute(factory, store(factory, raw), {"id": "A1"}, mode="run")
    assert ex.status == "completed", ex.error
    assert nodes["get"].output == {"status": 200, "body": {"id": "A1", "status": "paid"}} and not nodes["get"].mocked
    assert hits == ["/orders/A1", ("/notes", {"order": "A1"})]
    for path, fragment in (("/missing", "HTTP 404"), ("/redirect", "HTTP 302"), ("/huge", "larger than")):
        raw = wf({"id": "get", "type": "http", "config": {"url": base + path}}, edges=[("start", "get", None)])
        ex, _ = execute(factory, store(factory, raw), mode="run")
        assert ex.status == "failed" and fragment in ex.error, (path, ex.error)
    assert "/latest/meta-data" not in str(hits)  # the redirect was not followed


def test_http_mock_is_used_only_in_test_runs_and_is_labelled(factory, http_server, monkeypatch):
    base, hits = http_server
    raw = wf({"id": "get", "type": "http", "config": {"url": "https://api.example.com/orders/1",
                                                      "mock_response": {"status": 200, "body": {"status": "paid"}}}},
             edges=[("start", "get", None)])
    vid = store(factory, raw)
    ex, nodes = execute(factory, vid, mode="test")
    assert ex.status == "completed" and nodes["get"].mocked and "MOCKED" in nodes["get"].detail["note"]
    ex, _ = execute(factory, vid, mode="run")
    assert ex.status == "failed" and "not on WORKFLOW_HTTP_ALLOWLIST" in ex.error
    assert hits == []


def test_database_records_are_real_and_test_runs_never_touch_live_data(factory):
    raw = wf({"id": "save", "type": "database", "config": {"operation": "put", "collection": "orders", "key": "{{input.id}}",
                                                           "value": {"total": "{{input.total}}"}}},
             {"id": "load", "type": "database", "config": {"operation": "get", "collection": "orders", "key": "{{input.id}}"}},
             {"id": "all", "type": "database", "config": {"operation": "list", "collection": "orders"}},
             edges=[("start", "save", None), ("save", "load", None), ("load", "all", None)])
    vid = store(factory, raw)
    ex, nodes = execute(factory, vid, {"id": "A1", "total": 9}, mode="test")
    assert nodes["load"].output == {"found": True, "value": {"total": 9}} and nodes["save"].output["created"]
    ex, nodes = execute(factory, vid, {"id": "A1", "total": 12}, mode="test")
    assert nodes["save"].output["created"] is False and nodes["all"].output["count"] == 1
    ex, nodes = execute(factory, vid, {"id": "B2", "total": 1}, mode="run")
    assert nodes["all"].output == {"items": [{"key": "B2", "value": {"total": 1}}], "count": 1}  # live ≠ test
    with factory() as s:
        assert {(r.namespace, r.key) for r in s.query(WorkflowRecord)} == {("test", "A1"), ("live", "B2")}


def test_notification_is_stored_for_the_executions_page(factory):
    raw = wf({"id": "tell", "type": "notify", "config": {"recipient": "sales@shop", "message": "New order {{input.id}}"}},
             edges=[("start", "tell", None)])
    ex, nodes = execute(factory, store(factory, raw), {"id": "A1"})
    with factory() as s:
        n = s.query(WorkflowNotification).one()
        assert (n.recipient, n.message, n.execution_id, n.mode) == ("sales@shop", "New order A1", ex.id, "test")


def test_cancellation_before_start_and_between_nodes(factory):
    raw = wf({"id": "a", "type": "ai", "config": {"prompt": "x"}}, {"id": "b", "type": "transform", "config": {"output": 1}},
             edges=[("start", "a", None), ("a", "b", None)])
    vid = store(factory, raw)
    with factory() as s:
        ex = engine.create_execution(s, s.get(WorkflowVersion, vid), {}, "test")
        ex.cancel_requested = True
        s.commit()
        eid = ex.id
    engine.run_execution(eid, factory, FakeProvider([]))
    with factory() as s:
        assert s.get(WorkflowExecution, eid).status == "cancelled"

    class CancelWhileRunning(FakeProvider):
        def complete(self, system, user):
            with factory() as s2:  # the user presses Cancel while node 'a' is running
                s2.query(WorkflowExecution).filter_by(status="running").update({"cancel_requested": True})
                s2.commit()
            return "done"
    ex, nodes = execute(factory, vid, provider=CancelWhileRunning([]))
    assert ex.status == "cancelled" and nodes["a"].status == "completed" and "b" not in nodes


def test_workflow_timeout_is_enforced_between_nodes(factory, monkeypatch):
    monkeypatch.setattr(settings, "workflow_timeout_s", 0.05)

    class Slow(FakeProvider):
        def complete(self, system, user):
            time.sleep(0.1)
            return "late"
    raw = wf({"id": "a", "type": "ai", "config": {"prompt": "x"}}, {"id": "b", "type": "transform", "config": {"output": 1}},
             edges=[("start", "a", None), ("a", "b", None)])
    ex, nodes = execute(factory, store(factory, raw), provider=Slow([]))
    assert ex.status == "failed" and "timed out" in ex.error and "'b'" in ex.error and "b" not in nodes


def test_oversized_node_output_fails_the_node(factory, monkeypatch):
    monkeypatch.setattr(settings, "workflow_node_output_bytes", 100)
    raw = wf({"id": "a", "type": "transform", "config": {"output": "{{input.blob}}"}}, edges=[("start", "a", None)])
    ex, _ = execute(factory, store(factory, raw), {"blob": "x" * 500})
    assert ex.status == "failed" and "larger than 100 bytes" in ex.error


def test_a_stored_cycle_is_refused_at_run_time_too(factory):
    raw = wf({"id": "a", "type": "transform", "config": {"output": 1}}, {"id": "b", "type": "transform", "config": {"output": 1}},
             edges=[("start", "a", None), ("a", "b", None), ("b", "a", None)])
    ex, nodes = execute(factory, store(factory, raw))
    assert ex.status == "failed" and "cycle" in ex.error and nodes == {}


def test_interrupted_executions_are_failed_on_startup(factory):
    vid = store(factory, ORDER)
    with factory() as s:
        ex = engine.create_execution(s, s.get(WorkflowVersion, vid), {}, "run")
        ex.status = "running"
        s.commit()
        assert engine.fail_interrupted_executions(s) == 1
        assert "interrupted" in s.get(WorkflowExecution, ex.id).error
