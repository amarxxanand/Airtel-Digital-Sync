"""ORM models for the whatsapp module (shared Base from app.core.db).

OWNERSHIP: advisor agent. Imported by app.core.db.init_db().
Use string IDs for cross-module references (no foreign keys).
The WhatsApp number is never stored in clear: only a salted hash
(app.core.privacy.hash_pii) for lookup and a masked form for display.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class WhatsAppConversation(Base):
    __tablename__ = "whatsapp_conversations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # WA-XXXXXXXX
    wa_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    wa_masked: Mapped[str] = mapped_column(String(32))
    session_id: Mapped[str | None] = mapped_column(String(32), nullable=True)  # advisor session
    journey_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(8), default="en")
    stage: Mapped[str] = mapped_column(String(16), default="lang")  # lang | advisor | quoted | kyc
    quote_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    partner_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    history: Mapped[list] = mapped_column(JSON, default=list)  # [{dir, ts, payload}] (inbound text redacted)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
