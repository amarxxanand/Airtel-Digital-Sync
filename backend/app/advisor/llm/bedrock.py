"""Claude via Amazon Bedrock (AWS credentials / instance role).

Same Messages API through ``anthropic.AnthropicBedrockMantle``; plain
``messages.create`` (server-side fallbacks are not supported on Bedrock).
"""

from __future__ import annotations

import os
import time
from typing import Any

from app.advisor.llm.anthropic_api import _text_of
from app.advisor.llm.base import BaseProvider, LLMError, parse_json_text
from app.core.config import get_settings


class BedrockProvider(BaseProvider):
    name = "bedrock"

    def __init__(self, client: Any = None, model: str | None = None) -> None:
        super().__init__()
        s = get_settings()
        self.model = model or s.bedrock_model
        self.region = s.aws_region
        self.timeout = s.llm_timeout_s
        self._client = client

    def _probe(self) -> bool:
        if self._client is not None:
            return True
        env = os.environ
        return bool(
            env.get("AWS_ACCESS_KEY_ID") or env.get("AWS_PROFILE") or env.get("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI")
            or env.get("AWS_WEB_IDENTITY_TOKEN_FILE") or os.path.exists(os.path.expanduser("~/.aws/credentials"))
            or env.get("UDYAM_ASSUME_INSTANCE_ROLE", "").lower() in {"1", "true", "yes"}
            or os.path.exists("/sys/hypervisor/uuid")  # EC2: instance role
        )

    @property
    def client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.AnthropicBedrockMantle(aws_region=self.region, max_retries=1)
        return self._client

    def _call(self, system: str, messages: list[dict[str, str]], schema: dict | None, timeout: float | None) -> str:
        output_config: dict[str, Any] = {"effort": "low"}
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        started = time.monotonic()
        try:
            resp = self.client.messages.create(
                model=self.model, max_tokens=8000, system=system, messages=messages,
                output_config=output_config, timeout=timeout or self.timeout,
            )
            text = _text_of(resp)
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
