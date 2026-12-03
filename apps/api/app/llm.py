"""LLM provider abstraction. Ollama first; hosted providers implement the same protocol."""
import json
import re
import time
from typing import Protocol

import httpx

from app.config import settings


def ollama_headers() -> dict[str, str]:
    """Auth header for a remote model server behind a proxy (settings.ollama_api_key); none for a local Ollama."""
    return {"Authorization": f"Bearer {settings.ollama_api_key}"} if settings.ollama_api_key else {}


def ollama_auth() -> dict:
    """httpx keyword arguments: `headers` only when a key is set, so calls to a local Ollama are unchanged."""
    h = ollama_headers()
    return {"headers": h} if h else {}


class LLMError(RuntimeError):
    """Model unavailable or returned unusable output. Message is safe to show the user."""


class LLMProvider(Protocol):
    name: str

    def complete_json(self, system: str, user: str, schema: dict) -> dict: ...

    def complete(self, system: str, user: str) -> str: ...


class OllamaProvider:
    def __init__(self, base_url: str, model: str, timeout: float | None = None, seed: int | None = None):
        self.name = f"ollama:{model}"
        self._url, self._model = base_url.rstrip("/"), model
        self._timeout = timeout or settings.llm_timeout_s
        # Bounded options: without num_predict a looping model generates until the HTTP timeout.
        # A fixed seed makes repeated runs identical; pass a different seed for independent samples.
        self.usage: list[dict] = []  # Ollama's own timing/token counts per call, for honest performance reporting
        self.options = {"temperature": 0.2, "seed": settings.llm_seed if seed is None else seed,
                        "num_ctx": settings.llm_num_ctx, "num_predict": settings.llm_num_predict}

    def _chat(self, system: str, user: str, fmt: dict | None) -> str:
        body = {
            "model": self._model,
            "stream": False,
            "options": self.options,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if fmt is not None:
            body["format"] = fmt  # Ollama structured outputs (JSON schema)
        try:
            r = httpx.post(f"{self._url}/api/chat", json=body, timeout=self._timeout, **ollama_auth())
        except httpx.TimeoutException as e:
            raise LLMError(f"Ollama timed out after {self._timeout:.0f}s ({self._model})") from e
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama unreachable at {self._url}: {e.__class__.__name__}") from e
        if r.status_code != 200:
            raise LLMError(f"Ollama error {r.status_code}: {r.text[:200]}")
        try:
            data = r.json()
            content = data["message"]["content"]
        except (ValueError, KeyError, TypeError) as e:
            raise LLMError("unexpected Ollama response shape") from e
        self.usage.append({k: data.get(k) for k in ("prompt_eval_count", "eval_count", "eval_duration", "total_duration", "load_duration")})
        if data.get("done_reason") == "length":
            raise LLMError(f"model output truncated at num_predict={settings.llm_num_predict} (done_reason=length)")
        return content

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        text = self._chat(system, user, schema)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError("model returned invalid JSON") from e
        if not isinstance(data, dict):
            raise LLMError("model returned non-object JSON")
        return data

    def complete(self, system: str, user: str) -> str:
        return self._chat(system, user, None)


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


class OpenAICompatibleProvider:
    """Any server speaking the OpenAI Chat Completions API (OpenAI, OpenRouter, Groq, … or local LM Studio, llama.cpp
    server, vLLM). Optional: the default stays a local Ollama. The user's key (LLM_API_KEY) is sent only to
    LLM_BASE_URL as a Bearer token and is never logged, stored or put into an error message."""

    def __init__(self, base_url: str, model: str, api_key: str = "", timeout: float | None = None, seed: int | None = None):
        self.name = f"openai-compatible:{model}"
        self._url, self._model, self._key = base_url.rstrip("/"), model, api_key
        self._timeout = timeout or settings.llm_timeout_s
        self._seed = settings.llm_seed if seed is None else seed
        self.usage: list[dict] = []  # mapped onto the same keys as Ollama's, for usage_summary()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}"} if self._key else {}

    def _safe(self, text: str) -> str:
        return text.replace(self._key, "[redacted]") if self._key else text

    def _post(self, body: dict) -> httpx.Response:
        if not self._url:
            raise LLMError("LLM_PROVIDER=openai_compatible needs LLM_BASE_URL (e.g. http://localhost:1234/v1)")
        try:
            return httpx.post(f"{self._url}/chat/completions", json=body, headers=self._headers(), timeout=self._timeout)
        except httpx.TimeoutException as e:
            raise LLMError(f"model server timed out after {self._timeout:.0f}s ({self._model})") from e
        except httpx.HTTPError as e:
            raise LLMError(f"model server unreachable at {self._url}: {e.__class__.__name__}") from e

    def _chat(self, system: str, user: str, json_mode: bool) -> str:
        body = {"model": self._model, "temperature": 0.2, "seed": self._seed, "max_tokens": settings.llm_num_predict,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        t0 = time.monotonic()
        r = self._post(body)
        if r.status_code == 400 and json_mode and "response_format" in r.text:
            body.pop("response_format")  # servers without JSON mode: the schema is still in the system prompt
            r = self._post(body)
        if r.status_code in (401, 403):
            raise LLMError(f"model server refused the request (HTTP {r.status_code}): check LLM_API_KEY")
        if r.status_code != 200:
            raise LLMError(self._safe(f"model server error {r.status_code}: {r.text[:200]}"))
        try:
            data = r.json()
            choice = data["choices"][0]
            content = choice["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise LLMError("unexpected response shape from the model server") from e
        u = data.get("usage") or {}
        self.usage.append({"prompt_eval_count": u.get("prompt_tokens"), "eval_count": u.get("completion_tokens"),
                           "total_duration": int((time.monotonic() - t0) * 1e9), "eval_duration": None, "load_duration": 0})
        if choice.get("finish_reason") == "length":
            raise LLMError(f"model output truncated at max_tokens={settings.llm_num_predict} (finish_reason=length)")
        return content

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        text = self._chat(f"{system}\n\nReply with ONE JSON object only, matching this JSON Schema:\n{json.dumps(schema)}", user, True)
        m = _FENCE.match(text)
        try:
            data = json.loads(m.group(1) if m else text)
        except json.JSONDecodeError as e:
            raise LLMError("model returned invalid JSON") from e
        if not isinstance(data, dict):
            raise LLMError("model returned non-object JSON")
        return data

    def complete(self, system: str, user: str) -> str:
        return self._chat(system, user, False)

    def models(self) -> list[str]:
        if not self._url:
            raise LLMError("LLM_PROVIDER=openai_compatible needs LLM_BASE_URL")
        try:
            r = httpx.get(f"{self._url}/models", headers=self._headers(), timeout=5)
        except httpx.HTTPError as e:
            raise LLMError(f"model server unreachable at {self._url}: {e.__class__.__name__}") from e
        if r.status_code in (401, 403):
            raise LLMError(f"model server refused the request (HTTP {r.status_code}): check LLM_API_KEY")
        if r.status_code != 200:
            raise LLMError(f"model server error {r.status_code} listing models")
        try:
            return sorted(m["id"] for m in r.json().get("data", []))
        except (ValueError, KeyError, TypeError) as e:
            raise LLMError("unexpected /models response from the model server") from e


class FakeProvider:
    """Deterministic provider for tests: returns queued responses in order."""

    name = "fake"

    def __init__(self, responses: list):
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []
        self.schemas: list[dict] = []  # schemas passed to complete_json, for asserting structured-output contracts

    def _next(self, system: str, user: str):
        self.calls.append((system, user))
        if not self.responses:
            raise LLMError("fake provider exhausted")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        self.schemas.append(schema)
        return self._next(system, user)

    def complete(self, system: str, user: str) -> str:
        return self._next(system, user)


def usage_summary(calls: list[dict]) -> dict | None:
    """Totals measured by Ollama itself (durations are nanoseconds). None when nothing was recorded."""
    if not calls:
        return None
    total = lambda k: sum(c.get(k) or 0 for c in calls)  # noqa: E731
    out_tokens, eval_ns = total("eval_count"), total("eval_duration")
    return {"calls": len(calls), "prompt_tokens": total("prompt_eval_count"), "output_tokens": out_tokens,
            "model_seconds": round(total("total_duration") / 1e9, 2), "load_seconds": round(total("load_duration") / 1e9, 2),
            "tokens_per_second": round(out_tokens / (eval_ns / 1e9), 1) if eval_ns else None}


def running_models() -> list[dict]:
    """What Ollama has loaded right now and how much of it sits in GPU memory (GET /api/ps). [] when unavailable
    (and always [] for an OpenAI-compatible server, which does not report it)."""
    if settings.llm_provider == "openai_compatible":
        return []
    try:
        r = httpx.get(f"{settings.ollama_base_url.rstrip('/')}/api/ps", timeout=5, **ollama_auth())
        r.raise_for_status()
        out = []
        for m in r.json().get("models", []):
            size, vram = m.get("size") or 0, m.get("size_vram") or 0
            out.append({"name": m.get("name"), "size": size, "size_vram": vram, "gpu_percent": round(100 * vram / size) if size else None})
        return out
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return []


def provider_for(model: str) -> LLMProvider:
    """A provider of the configured kind (LLM_PROVIDER) for `model`."""
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(settings.llm_base_url, model, settings.llm_api_key)
    return OllamaProvider(settings.ollama_base_url, model)


def get_provider() -> LLMProvider:
    return provider_for(settings.llm_model)


def installed_models() -> list[str]:
    """Models the configured server offers (Ollama: pulled models; OpenAI-compatible: GET /models). The only names a
    request may choose from."""
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(settings.llm_base_url, settings.llm_model, settings.llm_api_key).models()
    try:
        r = httpx.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags", timeout=5, **ollama_auth())
        if r.status_code in (401, 403):  # reachable, but the proxy in front of it refused the key
            raise LLMError(f"model server refused the request (HTTP {r.status_code}): check OLLAMA_API_KEY")
        r.raise_for_status()
        return sorted(m["name"] for m in r.json().get("models", []))
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        raise LLMError(f"Ollama unreachable at {settings.ollama_base_url}: {e.__class__.__name__}") from e
