"""ORM models for the advisor module (shared Base from app.core.db).

OWNERSHIP: advisor agent. Imported by app.core.db.init_db().
Use string IDs for cross-module references (no foreign keys).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class AdvisorSession(Base):
    __tablename__ = "advisor_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # ADV-XXXXXXXX
    journey_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    language: Mapped[str] = mapped_column(String(8), default="en")
    channel: Mapped[str] = mapped_column(String(16), default="web")  # web | whatsapp | assisted | voice
    state: Mapped[str] = mapped_column(String(24), default="GREETING")
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    # Redacted (app.core.privacy.redact_text) conversation log.
    transcript: Mapped[list] = mapped_column(JSON, default=list)
    last_recommendation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Dialog bookkeeping: asked question groups, excluded products, flags.
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    partner_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    assisted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
