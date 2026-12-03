"""OpenAI-compatible provider against a REAL local HTTP server that speaks the Chat Completions API.
No paid or external service is contacted."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import llm, readiness
from app.config import settings
from app.llm import LLMError, OpenAICompatibleProvider

KEY = "sk-test-0123456789abcdefghijklmnop"


@pytest.fixture
def server():
    state = {"requests": [], "reply": None, "status": 200, "reject_json_mode": False}

    class H(BaseHTTPRequestHandler):
        def _send(self, code, obj):
            raw = json.dumps(obj).encode() if not isinstance(obj, bytes) else obj
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            state["requests"].append(("GET", self.path, self.headers.get("authorization"), None))
            if self.headers.get("authorization") != f"Bearer {KEY}":
                return self._send(401, {"error": {"message": "bad key"}})
            self._send(200, {"object": "list", "data": [{"id": "gpt-x"}, {"id": "local-7b"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            state["requests"].append(("POST", self.path, self.headers.get("authorization"), body))
            if self.headers.get("authorization") != f"Bearer {KEY}":
                return self._send(401, {"error": {"message": f"invalid key {self.headers.get('authorization')}"}})
            if state["reject_json_mode"] and "response_format" in body:
                return self._send(400, {"error": {"message": "response_format is not supported"}})
            if state["status"] != 200:
                return self._send(state["status"], {"error": {"message": f"upstream failed for key {KEY}"}})
            content, finish = state["reply"]
            self._send(200, {"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": finish}],
                             "usage": {"prompt_tokens": 11, "completion_tokens": 7}})

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/v1", state
    srv.shutdown()


def test_json_and_text_completions_with_the_users_key(server):
    url, st = server
    p = OpenAICompatibleProvider(url, "gpt-x", KEY)
    st["reply"] = ('```json\n{"name": "Orders", "kind": "code"}\n```', "stop")
    assert p.complete_json("Design a Skill.", "count rows", {"type": "object", "required": ["name"]}) == {"name": "Orders", "kind": "code"}
    method, path, auth, body = st["requests"][-1]
    assert (method, path, auth) == ("POST", "/v1/chat/completions", f"Bearer {KEY}")
    assert body["model"] == "gpt-x" and body["response_format"] == {"type": "json_object"} and body["seed"] == settings.llm_seed
    assert '"required": ["name"]' in body["messages"][0]["content"]       # the schema travels in the system prompt
    st["reply"] = ("def run(data): ...", "stop")
    assert p.complete("Write code.", "x") == "def run(data): ..."
    assert "response_format" not in st["requests"][-1][3]
    assert llm.usage_summary(p.usage)["prompt_tokens"] == 22 and p.name == "openai-compatible:gpt-x"


def test_servers_without_json_mode_still_work(server):
    url, st = server
    st["reject_json_mode"], st["reply"] = True, ('{"ok": true}', "stop")
    assert OpenAICompatibleProvider(url, "local-7b", KEY).complete_json("s", "u", {"type": "object"}) == {"ok": True}
    assert ["response_format" in r[3] for r in st["requests"]] == [True, False]


def test_errors_are_honest_and_never_contain_the_key(server):
    url, st = server
    with pytest.raises(LLMError, match="check LLM_API_KEY") as e:
        OpenAICompatibleProvider(url, "gpt-x", "sk-wrong-key-123456789012345").complete("s", "u")
    assert "sk-wrong" not in str(e.value)
    st["status"] = 500
    with pytest.raises(LLMError) as e:
        OpenAICompatibleProvider(url, "gpt-x", KEY).complete("s", "u")
    assert "model server error 500" in str(e.value) and KEY not in str(e.value) and "[redacted]" in str(e.value)
    st["status"], st["reply"] = 200, ("partial", "length")
    with pytest.raises(LLMError, match="truncated"):
        OpenAICompatibleProvider(url, "gpt-x", KEY).complete("s", "u")
    st["reply"] = ("[1, 2]", "stop")
    with pytest.raises(LLMError, match="non-object JSON"):
        OpenAICompatibleProvider(url, "gpt-x", KEY).complete_json("s", "u", {})
    with pytest.raises(LLMError, match="unreachable"):
        OpenAICompatibleProvider("http://127.0.0.1:9/v1", "gpt-x", KEY).complete("s", "u")
    with pytest.raises(LLMError, match="needs LLM_BASE_URL"):
        OpenAICompatibleProvider("", "gpt-x", KEY).complete("s", "u")


def test_provider_selection_models_and_readiness_follow_the_settings(server, monkeypatch):
    url, st = server
    assert isinstance(llm.get_provider(), llm.OllamaProvider)                  # default: local Ollama, nothing to configure
    monkeypatch.setattr(settings, "llm_provider", "openai_compatible")
    monkeypatch.setattr(settings, "llm_base_url", url)
    monkeypatch.setattr(settings, "llm_api_key", KEY)
    monkeypatch.setattr(settings, "llm_model", "gpt-x")
    p = llm.get_provider()
    assert isinstance(p, OpenAICompatibleProvider) and p.name == "openai-compatible:gpt-x"
    assert llm.installed_models() == ["gpt-x", "local-7b"] and llm.running_models() == []
    assert readiness.model_ok() is True
    monkeypatch.setattr(settings, "llm_api_key", "wrong")
    assert readiness.model_ok() is False
    with pytest.raises(LLMError, match="check LLM_API_KEY"):
        llm.installed_models()


def test_studio_model_choice_uses_the_configured_server(client, server, monkeypatch):
    url, st = server
    for k, v in (("llm_provider", "openai_compatible"), ("llm_base_url", url), ("llm_api_key", KEY), ("llm_model", "gpt-x")):
        monkeypatch.setattr(settings, k, v)
    m = client.get("/studio/models").json()
    assert (m["default"], m["installed"], m["error"]) == ("gpt-x", ["gpt-x", "local-7b"], None)
    r = client.post("/studio/skills/plan", json={"prompt": "Count rows in a CSV file please", "model": "not-offered"})
    assert r.status_code == 422 and "not offered by the model server" in r.json()["detail"]
    assert KEY not in json.dumps(m)
