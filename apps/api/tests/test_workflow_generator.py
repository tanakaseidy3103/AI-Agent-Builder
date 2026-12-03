"""AI workflow generator with a scripted FakeProvider: the model proposes, the validator decides, nothing is saved."""
from app.llm import LLMError
from app.models import Workflow
from tests.fixtures import SPEC_INSTR
from tests.test_api import _generate

PROMPT = ("When a new order arrives, save it, and if the total is at least 100 notify the sales team; "
          "return the order id.")

GOOD = {"name": "New order intake", "description": "Saves orders and alerts sales on big ones",
        "explanation": "Manual trigger with the order. It is saved, then big orders notify sales.",
        "definition": {"nodes": [
            {"id": "start", "type": "trigger", "config": {"kind": "manual"}},
            {"id": "save", "type": "database", "label": "Save order", "config": {"operation": "put", "collection": "orders",
                                                                                  "key": "{{input.id}}", "value": "{{input}}"}},
            {"id": "big", "type": "condition", "config": {"left": "{{input.total}}", "op": "gte", "right": 100}},
            {"id": "tell", "type": "notify", "config": {"recipient": "sales", "message": "Order {{input.id}}"}},
            {"id": "done", "type": "output", "config": {"output": {"id": "{{input.id}}"}}}],
            "edges": [{"id": "e1", "source": "start", "target": "save"}, {"id": "e2", "source": "save", "target": "big"},
                      {"id": "e3", "source": "big", "target": "tell", "source_handle": "true"},
                      {"id": "e4", "source": "big", "target": "done", "source_handle": "false"},
                      {"id": "e5", "source": "tell", "target": "done", "source_handle": ""}]}}
BROKEN = {**GOOD, "definition": {**GOOD["definition"], "edges": GOOD["definition"]["edges"][:2]}}  # condition w/o branches


def test_a_valid_draft_is_returned_for_review_and_not_saved(client, fake, factory):
    fake.responses = [GOOD]
    r = client.post("/studio/workflows/generate", json={"prompt": PROMPT})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["report"]["status"] == "valid" and out["saved"] is False and out["repaired"] is False
    assert out["explanation"].startswith("Manual trigger")
    xs = {n["id"]: n["position"]["x"] for n in out["definition"]["nodes"]}
    assert xs["start"] < xs["save"] < xs["big"] < xs["tell"] < xs["done"]      # laid out left to right by depth
    assert next(e for e in out["definition"]["edges"] if e["id"] == "e5")["source_handle"] is None
    with factory() as s:
        assert s.query(Workflow).count() == 0
    system, user = fake.calls[0]
    assert "exactly one node of type \"trigger\"" in system.lower() and PROMPT in user
    assert fake.schemas[0]["required"] == ["name", "explanation", "definition"]


def test_the_model_sees_only_runnable_skills_with_their_required_inputs(client, fake):
    _generate(client, fake, [SPEC_INSTR], "Write commit messages from diffs")
    fake.responses = [GOOD]
    client.post("/studio/workflows/generate", json={"prompt": PROMPT})
    user = fake.calls[-1][1]
    assert '"slug": "commit-message-writer"' in user and '"version": "0.1.0"' in user
    assert '"required_input": ' + str(SPEC_INSTR["input_schema"]["required"]).replace("'", '"') in user


def test_an_invalid_draft_gets_one_repair_round_with_the_exact_failures(client, fake):
    fake.responses = [BROKEN, GOOD]
    out = client.post("/studio/workflows/generate", json={"prompt": PROMPT}).json()
    assert out["report"]["status"] == "valid" and out["repaired"] is True
    assert "no 'true' or 'false' branch" in fake.calls[1][1]


def test_still_invalid_after_repair_returns_the_draft_and_its_report_for_manual_editing(client, fake):
    fake.responses = [BROKEN, BROKEN]
    out = client.post("/studio/workflows/generate", json={"prompt": PROMPT}).json()
    assert out["report"]["status"] == "invalid" and out["repaired"] is True
    assert any("no 'true' or 'false' branch" in c["message"] for c in out["report"]["checks"] if c["status"] == "fail")


def test_model_down_and_unusable_output_are_clear_errors(client, fake):
    fake.responses = [LLMError("connection refused")]
    r = client.post("/studio/workflows/generate", json={"prompt": PROMPT})
    assert r.status_code == 503 and "model unavailable" in r.json()["detail"]
    fake.responses = [{"name": "x", "explanation": "y"}]
    r = client.post("/studio/workflows/generate", json={"prompt": PROMPT})
    assert r.status_code == 422 and "no workflow definition" in r.json()["detail"]
    assert client.post("/studio/workflows/generate", json={"prompt": "short"}).status_code == 422


def test_a_generated_draft_can_be_saved_and_test_run(client, fake):
    fake.responses = [GOOD]
    out = client.post("/studio/workflows/generate", json={"prompt": PROMPT}).json()
    w = client.post("/studio/workflows", json={"name": out["name"], "definition": out["definition"], "source": "ai",
                                              "prompt": PROMPT}).json()
    assert w["version"]["source"] == "ai" and w["version"]["prompt"] == PROMPT
    ex = client.post(f"/studio/workflows/{w['id']}/executions", json={"input": {"id": "A9", "total": 300}}).json()
    ex = client.get(f"/studio/executions/{ex['id']}").json()
    assert ex["status"] == "completed" and ex["output"] == {"id": "A9"}
    assert [n["status"] for n in ex["nodes"]] == ["completed"] * 5
