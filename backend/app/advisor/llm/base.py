"""LLM provider protocol + shared helpers. OWNERSHIP: advisor agent.

Providers only ever (a) extract slots as JSON and (b) phrase text. Every
caller validates the output and falls back to deterministic templates, so a
provider may raise ``LLMError`` freely.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Protocol, runtime_checkable


class LLMError(Exception):
    """Provider unavailable / timed out / refused / returned invalid output."""


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model: str | None

    def complete_json(
        self, system: str, messages: list[dict[str, str]], json_schema: dict[str, Any], timeout: float | None = None
    ) -> dict[str, Any]: ...

    def complete_text(self, system: str, messages: list[dict[str, str]], timeout: float | None = None) -> str: ...

    def status(self) -> dict[str, Any]: ...


class BaseProvider:
    """Latency/error bookkeeping + cached availability shared by providers."""

    name = "base"
    model: str | None = None
    availability_ttl_s = 60.0

    def __init__(self) -> None:
        self.last_latency_ms: int | None = None
        self.last_error: str | None = None
        self._avail: bool | None = None
        self._avail_at = 0.0

    # -- availability ---------------------------------------------------------
    def _probe(self) -> bool:  # pragma: no cover - overridden
        return False

    def available(self) -> bool:
        now = time.monotonic()
        if self._avail is None or now - self._avail_at > self.availability_ttl_s:
            try:
                self._avail = bool(self._probe())
            except Exception as exc:  # never raise from a status probe
                self._avail = False
                self.last_error = f"probe: {type(exc).__name__}"
            self._avail_at = now
        return bool(self._avail)

    def _mark(self, ok: bool, started: float, error: str | None = None) -> None:
        self.last_latency_ms = int((time.monotonic() - started) * 1000)
        self.last_error = error
        if not ok and error and ("timeout" in error.lower() or "connect" in error.lower()):
            # A dead endpoint: stop trying for a while (template path is instant).
            self._avail, self._avail_at = False, time.monotonic()
        elif ok:
            self._avail, self._avail_at = True, time.monotonic()

    def status(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "model": self.model,
            "available": self.available(),
            "last_latency_ms": self.last_latency_ms,
            "last_error": self.last_error,
        }


def parse_json_text(text: str) -> dict[str, Any]:
    """Parse a JSON object from model text (tolerates ```json fences / prose)."""
    if not text:
        raise LLMError("empty response")
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.S)
    if fence:
        t = fence.group(1)
    try:
        val = json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, re.S)
        if not m:
            raise LLMError("no JSON object in response") from None
        try:
            val = json.loads(m.group(0))
        except json.JSONDecodeError as exc:
            raise LLMError(f"invalid JSON: {exc}") from None
    if not isinstance(val, dict):
        raise LLMError("JSON is not an object")
    return val
