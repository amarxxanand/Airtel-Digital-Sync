"""Local open-source model via Ollama (/api/chat). Dev box: RTX 3060."""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.advisor.llm.base import BaseProvider, LLMError, parse_json_text
from app.core.config import get_settings


class OllamaProvider(BaseProvider):
    name = "ollama"

    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        super().__init__()
        s = get_settings()
        self.base_url = (base_url or s.ollama_base_url).rstrip("/")
        self.model = model or s.ollama_model
        self.timeout = s.llm_timeout_s

    def _probe(self) -> bool:
        r = httpx.get(f"{self.base_url}/api/tags", timeout=1.5)
        if r.status_code != 200:
            return False
        names = {m.get("name", "") for m in r.json().get("models", [])}
        base = self.model.split(":")[0] if self.model else ""
        return not names or self.model in names or any(n.split(":")[0] == base for n in names)

    def _chat(self, system: str, messages: list[dict[str, str]], fmt: Any, timeout: float | None) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
            "options": {"temperature": 0.2, "num_ctx": 4096},
            "keep_alive": "30m",
        }
        if fmt is not None:
            payload["format"] = fmt
        started = time.monotonic()
        try:
            r = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=timeout or self.timeout)
            r.raise_for_status()
            text = (r.json().get("message") or {}).get("content") or ""
        except httpx.TimeoutException as exc:
            self._mark(False, started, "timeout")
            raise LLMError("timeout") from exc
        except httpx.HTTPError as exc:
            self._mark(False, started, f"connect/http error: {type(exc).__name__}")
            raise LLMError(str(exc)) from exc
        except ValueError as exc:
            self._mark(False, started, "invalid response body")
            raise LLMError("invalid response body") from exc
        if not text.strip():
            self._mark(False, started, "empty response")
            raise LLMError("empty response")
        self._mark(True, started)
        return text

    def complete_json(self, system, messages, json_schema, timeout=None) -> dict[str, Any]:
        return parse_json_text(self._chat(system, messages, json_schema, timeout))

    def complete_text(self, system, messages, timeout=None) -> str:
        return self._chat(system, messages, None, timeout).strip()
