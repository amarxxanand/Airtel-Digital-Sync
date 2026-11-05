"""Claude via the first-party Anthropic API (ANTHROPIC_API_KEY).

Uses the beta server-side fallback when the SDK/API accepts it, otherwise a
plain ``messages.create``. Never sends sampling params or assistant prefill.
"""

from __future__ import annotations

import os
import time
from typing import Any

from app.advisor.llm.base import BaseProvider, LLMError, parse_json_text
from app.core.config import get_settings

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _text_of(resp: Any) -> str:
    if getattr(resp, "stop_reason", None) == "refusal":
        raise LLMError("refusal")
    try:
        return next(b.text for b in resp.content if b.type == "text")
    except StopIteration:
        raise LLMError("no text block") from None


class AnthropicProvider(BaseProvider):
    name = "anthropic"

    def __init__(self, client: Any = None, model: str | None = None) -> None:
        super().__init__()
        s = get_settings()
        self.model = model or s.anthropic_model
        self.timeout = s.llm_timeout_s
        self._client = client
        self._use_beta = True

    def _probe(self) -> bool:
        return self._client is not None or bool(os.getenv("ANTHROPIC_API_KEY"))

    @property
    def client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(max_retries=1)
        return self._client

    def _create(self, system: str, messages: list[dict[str, str]], schema: dict | None, timeout: float | None) -> Any:
        output_config: dict[str, Any] = {"effort": "low"}
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=8000,
            system=system,
            messages=messages,
            output_config=output_config,
            timeout=timeout or self.timeout,
        )
        if self._use_beta:
            try:
                return self.client.beta.messages.create(**kwargs, betas=[FALLBACK_BETA], fallbacks="default")
            except Exception as exc:  # TypeError or BadRequestError about fallbacks/betas
                msg = str(exc).lower()
                is_bad_request = type(exc).__name__ == "BadRequestError"
                if not (isinstance(exc, TypeError) or (is_bad_request and ("fallback" in msg or "beta" in msg))):
                    raise
                self._use_beta = False
        return self.client.messages.create(**kwargs)

    def _call(self, system: str, messages: list[dict[str, str]], schema: dict | None, timeout: float | None) -> str:
        started = time.monotonic()
        try:
            text = _text_of(self._create(system, messages, schema, timeout))
        except LLMError as exc:
            self._mark(False, started, str(exc))
            raise
        except Exception as exc:
            name = type(exc).__name__
            self._mark(False, started, "timeout" if "Timeout" in name else name)
            raise LLMError(name) from exc
        self._mark(True, started)
        return text

    def complete_json(self, system, messages, json_schema, timeout=None) -> dict[str, Any]:
        return parse_json_text(self._call(system, messages, json_schema, timeout))

    def complete_text(self, system, messages, timeout=None) -> str:
        return self._call(system, messages, None, timeout).strip()
