"""Gemini Flash via the Google AI Studio REST API (UDYAM_GEMINI_API_KEY or GEMINI_API_KEY).

Plain httpx like the Ollama provider, so the image needs no Google SDK. The key
goes in a header, never the URL, so it cannot leak into logged URLs.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

from app.advisor.llm.base import BaseProvider, LLMError, parse_json_text
from app.core.config import get_settings

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiProvider(BaseProvider):
    name = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        super().__init__()
        s = get_settings()
        self.api_key = api_key or s.gemini_api_key or os.getenv("GEMINI_API_KEY")
        self.model = model or s.gemini_model
        self.thinking_level = s.gemini_thinking_level
        self.timeout = s.llm_timeout_s

    def _probe(self) -> bool:
        return bool(self.api_key)

    def _generate(self, system: str, messages: list[dict[str, str]], schema: dict | None, timeout: float | None) -> str:
        if not self.api_key:
            raise LLMError("no API key")
        config: dict[str, Any] = {"temperature": 0.2}
        if self.thinking_level:
            config["thinkingConfig"] = {"thinkingLevel": self.thinking_level}
        if schema is not None:
            config.update(responseMimeType="application/json", responseJsonSchema=schema)
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                         for m in messages],
            "generationConfig": config,
        }
        started = time.monotonic()
        try:
            r = httpx.post(API_URL.format(model=self.model), headers={"x-goog-api-key": self.api_key},
                           json=payload, timeout=timeout or self.timeout)
            r.raise_for_status()
            data = r.json()
        except httpx.TimeoutException as exc:
            self._mark(False, started, "timeout")
            raise LLMError("timeout") from exc
        except httpx.HTTPStatusError as exc:
            # 429 = free-tier quota used up, 503 = model overloaded: both rest the provider for a while.
            code = exc.response.status_code
            self._mark(False, started, f"connect/http error: {code}")
            raise LLMError(f"http {code}") from exc
        except httpx.HTTPError as exc:
            self._mark(False, started, f"connect/http error: {type(exc).__name__}")
            raise LLMError(str(exc)) from exc
        except ValueError as exc:
            self._mark(False, started, "invalid response body")
            raise LLMError("invalid response body") from exc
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
