"""Deterministic-only provider: always unavailable (templates are used)."""

from __future__ import annotations

from typing import Any

from app.advisor.llm.base import BaseProvider, LLMError


class NoneProvider(BaseProvider):
    name = "none"
    model = None

    def _probe(self) -> bool:
        return False

    def complete_json(self, system, messages, json_schema, timeout=None) -> dict[str, Any]:
        raise LLMError("LLM disabled (provider=none)")

    def complete_text(self, system, messages, timeout=None) -> str:
        raise LLMError("LLM disabled (provider=none)")
