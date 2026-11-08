"""Gemini Flash via the Google AI Studio REST API (UDYAM_GEMINI_API_KEY or GEMINI_API_KEY).

Plain httpx like the Ollama provider, so the image needs no Google SDK. The key
goes in a header, never the URL, so it cannot leak into logged URLs.

Gemini 3.x request rules this follows (ai.google.dev, Nov 2026):
- no ``temperature``/``top_p``/``top_k``: deprecated for Gemini 3.x, ignored today and
  an error on future models;
- ``thinkingLevel`` must be one the model accepts: 3.5 Flash-Lite and 3.6 Flash take ``minimal``,
  3.7/3.8 Flash and the Pro models reject it and need ``low`` or higher;
- the conversation must not end with a ``model`` turn.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any

import httpx

from app.advisor.llm.base import BaseProvider, LLMError, parse_json_text
from app.core.config import get_settings

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Thinking levels from cheapest to most expensive. None = send no thinkingConfig (model default).
THINKING_LEVELS = ("minimal", "low", "medium", "high")
# Models confirmed to accept "minimal". Anything else gets "low" instead, which every Gemini 3.x model accepts.
MINIMAL_OK = ("gemini-3-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash")


def effective_thinking_level(model: str, configured: str | None) -> str | None:
    level = (configured or "").strip().lower() or None
    if level == "minimal" and not model.startswith(MINIMAL_OK):
        return "low"
    return level


def _google_message(resp: httpx.Response) -> str:
    """Google's own error text ("Quota exceeded ...", "API key not valid ..."), shortened. It never holds the key."""
    try:
        msg = (resp.json().get("error") or {}).get("message") or ""
    except ValueError:
        msg = ""
    msg = " ".join(str(msg).split())
    return msg[:160] + ("..." if len(msg) > 160 else "")


class GeminiProvider(BaseProvider):
    name = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        super().__init__()
        s = get_settings()
        self.api_key = api_key or s.gemini_api_key or os.getenv("GEMINI_API_KEY")
        self.model = model or s.gemini_model
        self.thinking_level = effective_thinking_level(self.model, s.gemini_thinking_level)
        self.timeout = s.llm_timeout_s
        self._client: httpx.Client | None = None
        self._client_lock = threading.Lock()

    def _probe(self) -> bool:
        return bool(self.api_key)

    def _http(self) -> httpx.Client:
        # One pooled client: each chat turn makes two calls, and reusing the TLS connection saves a handshake each.
        with self._client_lock:
            if self._client is None:
                self._client = httpx.Client(timeout=self.timeout)
            return self._client

    def _payload(self, system: str, messages: list[dict[str, str]], schema: dict | None) -> dict[str, Any]:
        contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                    for m in messages]
        if not contents or contents[-1]["role"] != "user":
            raise LLMError("the conversation must end with a user turn")
        config: dict[str, Any] = {}
        if self.thinking_level:
            config["thinkingConfig"] = {"thinkingLevel": self.thinking_level}
        if schema is not None:
            config.update(responseMimeType="application/json", responseJsonSchema=schema)
        return {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": config}

    def _step_down_thinking(self) -> bool:
        """After a 400 about the thinking level: try the next level up, then the model default. True if changed."""
        if self.thinking_level is None:
            return False
        i = THINKING_LEVELS.index(self.thinking_level) if self.thinking_level in THINKING_LEVELS else -1
        self.thinking_level = "low" if i < THINKING_LEVELS.index("low") else None
        return True

    def _generate(self, system: str, messages: list[dict[str, str]], schema: dict | None, timeout: float | None) -> str:
        if not self.api_key:
            raise LLMError("no API key")
        started = time.monotonic()
        for _ in range(3):  # at most minimal -> low -> model default
            payload = self._payload(system, messages, schema)
            try:
                r = self._http().post(API_URL.format(model=self.model), headers={"x-goog-api-key": self.api_key},
                                      json=payload, timeout=timeout or self.timeout)
                if r.status_code == 400 and "thinking" in _google_message(r).lower() and self._step_down_thinking():
                    continue  # this model rejects the level; the next try (and later calls) use the fallback
                r.raise_for_status()
                data = r.json()
                break
            except httpx.TimeoutException as exc:
                self._mark(False, started, "timeout")
                raise LLMError("timeout") from exc
            except httpx.HTTPStatusError as exc:
                # 429 = quota used up, 503 = model overloaded, 400/403 = bad key or request: all rest the provider
                # for a while ("connect" in the error), so turns use templates at once instead of waiting.
                code = exc.response.status_code
                detail = _google_message(exc.response)
                self._mark(False, started, f"connect/http error: {code}" + (f" ({detail})" if detail else ""))
                raise LLMError(f"http {code}") from exc
            except httpx.HTTPError as exc:
                self._mark(False, started, f"connect/http error: {type(exc).__name__}")
                raise LLMError(str(exc)) from exc
            except ValueError as exc:
                self._mark(False, started, "invalid response body")
                raise LLMError("invalid response body") from exc
        else:  # pragma: no cover - _step_down_thinking can only succeed twice
            raise LLMError("thinking level rejected")
        cand = (data.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text.strip():
            reason = cand.get("finishReason") or (data.get("promptFeedback") or {}).get("blockReason") or "no text"
            self._mark(False, started, f"empty response ({reason})")
            raise LLMError(f"empty response ({reason})")
        self._mark(True, started)
        return text

    def complete_json(self, system, messages, json_schema, timeout=None) -> dict[str, Any]:
        return parse_json_text(self._generate(system, messages, json_schema, timeout))

    def complete_text(self, system, messages, timeout=None) -> str:
        return self._generate(system, messages, None, timeout).strip()

    def status(self) -> dict[str, Any]:
        return {**super().status(), "thinking_level": self.thinking_level}
