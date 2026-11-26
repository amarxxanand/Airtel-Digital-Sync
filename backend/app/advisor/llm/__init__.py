"""Configurable LLM provider (``UDYAM_LLM_PROVIDER``). OWNERSHIP: advisor agent.

``get_provider()`` is cached per provider setting; ``provider_status()`` is
used by ``/api/v1/health`` and never raises (availability cached ~60 s).
"""

from __future__ import annotations

import threading
from typing import Any

from app.advisor.llm.base import BaseProvider, LLMError, LLMProvider
from app.core.config import get_settings

__all__ = ["LLMError", "LLMProvider", "get_provider", "provider_status", "reset_provider"]

_lock = threading.Lock()
_cache: dict[str, BaseProvider] = {}


def _build(name: str) -> BaseProvider:
    if name == "ollama":
        from app.advisor.llm.ollama import OllamaProvider

        return OllamaProvider()
    if name == "anthropic":
        from app.advisor.llm.anthropic_api import AnthropicProvider

        return AnthropicProvider()
    if name == "bedrock":
        from app.advisor.llm.bedrock import BedrockProvider

        return BedrockProvider()
    if name == "gemini":
        from app.advisor.llm.gemini import GeminiProvider

        return GeminiProvider()
    if name == "local_nlu":
        from app.advisor.llm.local_nlu import LocalNluProvider

        return LocalNluProvider()
    from app.advisor.llm.none import NoneProvider

    return NoneProvider()


def get_provider() -> BaseProvider:
    name = get_settings().llm_provider
    with _lock:
        p = _cache.get(name)
        if p is None:
            try:
                p = _build(name)
            except Exception:
                from app.advisor.llm.none import NoneProvider

                p = NoneProvider()
            _cache[name] = p
        return p


def reset_provider() -> None:
    with _lock:
        _cache.clear()


def provider_status() -> dict[str, Any]:
    try:
        return get_provider().status()
    except Exception as exc:  # pragma: no cover - defensive
        return {"provider": get_settings().llm_provider, "model": None, "available": False,
                "last_latency_ms": None, "last_error": type(exc).__name__}
