"""n8n interoperability foundation. The n8n documents here are HAND-WRITTEN in n8n's documented export format; they
were not exported from a running n8n instance (none is available in this environment)."""
import json

from app.workflows import n8n
from tests.test_workflow_api import ORDER_FLOW, create

N8N_ORDER = {
    "name": "Order intake (n8n)",
    "nodes": [
        {"id": "1", "name": "When clicking Test", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1, "position": [0, 0], "parameters": {}},
        {"id": "2", "name": "Shape order", "type": "n8n-nodes-base.set", "typeVersion": 3.4, "position": [220, 0],
         "parameters": {"assignments": {"assignments": [
             {"name": "id", "value": "={{ $json.order_id }}", "type": "string"},
             {"name": "total", "value": "={{ $json.amount }}", "type": "number"}]}}},
        {"id": "3", "name": "Big order?", "type": "n8n-nodes-base.if", "typeVersion": 2, "position": [440, 0],
         "parameters": {"conditions": {"conditions": [{"leftValue": "={{ $json.total }}", "rightValue": 100,
                                                       "operator": {"type": "number", "operation": "gt"}}]}}},
        {"id": "4", "name": "Look up customer", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": [660, -100],
         "parameters": {"method": "GET", "url": "=https://crm.example.com/customers/{{ $('Shape order').item.json.id }}",
                        "authentication": "genericCredentialType"},
         "credentials": {"httpHeaderAuth": {"id": "9", "name": "CRM key"}}},
        {"id": "5", "name": "Tell sales", "type": "n8n-nodes-base.slack", "typeVersion": 2, "position": [880, -100],
         "parameters": {"channel": "#sales", "text": "=Big order {{ $('Shape order').item.json.id }}"}},
        {"id": "6", "name": "Custom JS", "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [660, 100],
         "parameters": {"jsCode": "return items.map(i => ({json: {x: eval(i.json.y)}}))"}},
        {"id": "7", "name": "Note", "type": "n8n-nodes-base.stickyNote", "typeVersion": 1, "position": [0, 300], "parameters": {}},
    ],
    "connections": {
        "When clicking Test": {"main": [[{"node": "Shape order", "type": "main", "index": 0}]]},
        "Shape order": {"main": [[{"node": "Big order?", "type": "main", "index": 0}]]},
        "Big order?": {"main": [[{"node": "Look up customer", "type": "main", "index": 0}],
                                [{"node": "Custom JS", "type": "main", "index": 0}]]},
        "Look up customer": {"main": [[{"node": "Tell sales", "type": "main", "index": 0}]]},
    },
}


def test_n8n_import_maps_what_it_can_and_reports_the_rest():
    out = n8n.import_workflow(N8N_ORDER)
    d = out["definition"]
    by_id = {n["id"]: n for n in d["nodes"]}
    assert [m["as"] for m in out["mapped"]] == ["trigger", "transform", "condition", "http", "notify"]
    assert out["unmapped"] == [{"node": "Custom JS", "type": "n8n-nodes-base.code",
                                "reason": "runs JavaScript/commands; AI Agent Builder does not run code outside sandboxed Skills. Rebuild it as a Skill."}]
    assert by_id["shape_order"]["config"]["output"] == {"id": "{{input.order_id}}", "total": "{{input.amount}}"}
    assert by_id["big_order"]["config"] == {"left": "{{nodes.shape_order.output.total}}", "op": "gt", "right": 100}
    assert by_id["look_up_customer"]["config"]["url"] == "https://crm.example.com/customers/{{nodes.shape_order.output.id}}"
    assert by_id["tell_sales"]["config"] == {"channel": "in_app", "recipient": "#sales",
                                             "message": "Big order {{nodes.shape_order.output.id}}"}
    assert {(e["source"], e["target"], e["source_handle"]) for e in d["edges"]} == {
        ("start", "shape_order", None), ("shape_order", "big_order", None), ("big_order", "look_up_customer", "true"),
        ("look_up_customer", "tell_sales", None)}
    text = " ".join(out["warnings"])
    assert "credentials were not imported" in text and "IN-APP notification" in text and "Custom JS" in text
    assert "CRM key" not in json.dumps(out)  # never carries credential references


def test_imported_draft_is_validated_and_not_saved(client):
    r = client.post("/studio/workflows/import", json={"document": N8N_ORDER})
    out = r.json()
    assert r.status_code == 200 and out["source_format"] == "n8n" and out["saved"] is False
    # honest result: the condition has only a 'true' branch left and the CRM host is not allowlisted
    fails = [c["message"] for c in out["report"]["checks"] if c["status"] == "fail"]
    assert out["report"]["status"] == "invalid" and any("crm.example.com" in m for m in fails)
    assert client.get("/studio/workflows").json() == []
    assert client.post("/studio/workflows/import", json={"document": {"nodes": "x"}}).status_code == 422


def test_unsupported_triggers_and_expressions_are_reported():
    doc = {"name": "hook", "nodes": [
        {"name": "Webhook", "type": "n8n-nodes-base.webhook", "parameters": {}},
        {"name": "Calc", "type": "n8n-nodes-base.set", "parameters": {"assignments": {"assignments": [
            {"name": "x", "value": "={{ $json.a * 2 + Math.random() }}"}]}}}],
        "connections": {"Webhook": {"main": [[{"node": "Calc", "type": "main", "index": 0}]]}}}
    out = n8n.import_workflow(doc)
    text = " ".join(out["warnings"])
    assert "MANUAL trigger" in text and "expression not translated" in text and "Math.random" in text


def test_n8n_export_never_contains_credentials_and_maps_skills_to_the_v1_api(client):
    flow = {"nodes": [{"id": "start", "type": "trigger"},
                      {"id": "scan", "type": "skill", "label": "Scan code", "config": {"skill": "python-code-analyzer",
                                                                                        "version": "1.0.0", "input": {"files": "{{input.files}}"}}},
                      {"id": "big", "type": "condition", "config": {"left": "{{nodes.scan.output.count}}", "op": "gt", "right": 0}},
                      {"id": "done", "type": "output", "config": {"output": {"issues": "{{nodes.scan.output.count}}"}}},
                      {"id": "ok", "type": "output", "config": {"output": "clean"}}],
            "edges": [{"id": "1", "source": "start", "target": "scan"}, {"id": "2", "source": "scan", "target": "big"},
                      {"id": "3", "source": "big", "target": "done", "source_handle": "true"},
                      {"id": "4", "source": "big", "target": "ok", "source_handle": "false"}]}
    out = n8n.export_workflow("Scan", flow)
    wf_ = out["workflow"]
    nodes = {n["name"]: n for n in wf_["nodes"]}
    scan = nodes["Scan code"]
    assert scan["type"] == "n8n-nodes-base.httpRequest" and scan["parameters"]["url"].endswith("/v1/skills/python-code-analyzer/run")
    assert "$('start').item.json.files" in scan["parameters"]["jsonBody"]
    assert nodes["big"]["parameters"]["conditions"]["conditions"][0]["leftValue"] == "={{ $('Scan code').item.json.count }}"
    assert wf_["connections"]["big"]["main"] == [[{"node": "done", "type": "main", "index": 0}], [{"node": "ok", "type": "main", "index": 0}]]
    blob = json.dumps(wf_)
    assert "aab_" not in blob.replace("aab_…", "") and "Bearer" not in blob and "credentials" not in blob
    assert any("no key is included" in w for w in out["warnings"])


def test_round_trips(client):
    w = create(client)
    native = client.get(f"/studio/workflows/{w['id']}/versions/1/export/native").json()["document"]
    back = client.post("/studio/workflows/import", json={"document": native}).json()
    assert back["source_format"] == "aab-workflow" and back["definition"] == ORDER_FLOW and back["report"]["status"] == "valid"
    exported = client.get(f"/studio/workflows/{w['id']}/versions/1/export/n8n").json()
    again = client.post("/studio/workflows/import", json={"document": exported["document"]}).json()
    kinds = sorted(m["as"] for m in again["mapped"])
    assert kinds == ["condition", "transform", "transform", "transform", "trigger"]  # database/notify -> No-Op placeholders
    assert client.get(f"/studio/workflows/{w['id']}/versions/1/export/zip").status_code == 422
