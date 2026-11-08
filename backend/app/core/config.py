"""Application settings.

All settings can be overridden with environment variables prefixed ``UDYAM_``
(e.g. ``UDYAM_LLM_PROVIDER=anthropic``) or via a ``.env`` file at the repo root
or in ``backend/``. Provider SDK credentials use their own standard variables
(``ANTHROPIC_API_KEY``; AWS credentials / instance role for Bedrock).
"""

from __future__ import annotations

import logging
import secrets
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]  # .../backend
REPO_DIR = BACKEND_DIR.parent
DEFAULT_ADMIN_TOKEN = "demo-admin-token"  # published in this repo: dev/test only

log = logging.getLogger("app.config")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_prefix="UDYAM_",
        extra="ignore",
    )

    # --- runtime -----------------------------------------------------------
    env: Literal["dev", "test", "prod"] = "dev"
    app_version: str = "1.0.0"
    data_dir: Path = REPO_DIR / "data"
    # Runtime state: SQLite DB, encrypted upload store, ML artifacts.
    var_dir: Path = BACKEND_DIR / "var"
    database_url: str | None = None  # default: sqlite file in var_dir
    # Built Next.js static export to serve at "/" (prod). Ignored if missing.
    frontend_dist: Path | None = None

    # "Today" for every date-based rule (dataset README: use 2026-07-15).
    reference_date: date = date(2026, 7, 15)

    # Public URL of the web app, used to build magic links / share links.
    public_base_url: str = "http://localhost:3000"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # --- GenAI advisor -----------------------------------------------------
    # ollama  = local open-source model (dev on RTX 3060)
    # anthropic = Claude via the Anthropic API (ANTHROPIC_API_KEY)
    # bedrock = Claude via Amazon Bedrock (AWS credentials / instance role)
    # gemini  = Gemini Flash via Google AI Studio (UDYAM_GEMINI_API_KEY or GEMINI_API_KEY; free tier)
    # none    = deterministic templates only (zero cost, always available)
    llm_provider: Literal["ollama", "anthropic", "bedrock", "gemini", "none"] = "ollama"
    llm_timeout_s: float = 30.0
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    anthropic_model: str = "claude-opus-5-5"
    bedrock_model: str = "anthropic.claude-opus-5-5"
    aws_region: str = "ap-south-1"
    # Gemini 3.5 Flash-Lite: the low-cost Gemini 3 model (GA, no shutdown date as of Nov 2026). Alternatives:
    # gemini-3.6-flash (stronger, 1-3 s a turn); gemini-3.8-flash is newest but allows 20 requests/day on the free tier.
    gemini_model: str = "gemini-3.5-flash-lite"
    # minimal | low | medium | high, or empty for the model default. "minimal" keeps replies fast on 3.6;
    # models that reject it (3.7/3.8 Flash, Pro) get "low" automatically (see advisor/llm/gemini.py).
    gemini_thinking_level: str = "minimal"
    gemini_api_key: str | None = None

    # --- Privacy / DPDP ----------------------------------------------------
    # Uploaded raw documents are processed in memory; only applications that
    # need human review keep an encrypted copy, purged after this many days.
    upload_retention_days: int = 30
    # Fernet key (urlsafe base64, 32 bytes). Auto-generated into var_dir in dev.
    encryption_key: str | None = None
    # Salt for hashing IPs / user agents in consent + audit logs.
    pii_hash_salt: str = "udyam-dev-salt-change-me"
    consent_notice_version: str = "2026-07-01.v1"

    # Token guarding demo/admin endpoints (simulate milestones, reset demo data).
    # In prod the public default is never accepted (see get_settings).
    admin_token: str = DEFAULT_ADMIN_TOKEN

    # --- OCR ---------------------------------------------------------------
    tesseract_cmd: str | None = None  # path override for pytesseract

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.var_dir / 'udyam.db').as_posix()}"

    def ensure_dirs(self) -> None:
        for sub in ("", "uploads", "ml", "quotes"):
            (self.var_dir / sub).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.env == "prod" and settings.admin_token in (DEFAULT_ADMIN_TOKEN, ""):
        # Fail closed: the default token is public, so a random one replaces it. It is logged once so an operator
        # running `docker compose up` can still use the demo console (`docker compose logs app | grep ADMIN`).
        settings.admin_token = secrets.token_hex(16)
        log.warning("UDYAM_ADMIN_TOKEN is not set, so the public default is refused. Admin token for this run: %s "
                    "(set UDYAM_ADMIN_TOKEN to choose a fixed one).", settings.admin_token)
    settings.ensure_dirs()
    return settings
