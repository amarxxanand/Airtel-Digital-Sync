"""ORM models for the partner module (shared Base from app.core.db).

OWNERSHIP: ml-partner agent. Imported by app.core.db.init_db().
Use string IDs for cross-module references (no foreign keys).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class Partner(Base):
    __tablename__ = "partners"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    type: Mapped[str] = mapped_column(String(16), default="channel_partner")  # channel_partner | field_rep
    city: Mapped[str | None] = mapped_column(String(80), nullable=True)
    state: Mapped[str | None] = mapped_column(String(80), nullable=True)
    languages: Mapped[list | None] = mapped_column(JSON, nullable=True)  # language codes
    # Commission rate factor in % of the first month's recurring value (100 = standard).
    commission_rate_pct: Mapped[float] = mapped_column(Float, default=100.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AttributionEvent(Base):
    __tablename__ = "partner_attribution_events"
    __table_args__ = (UniqueConstraint("event", "ref_id", name="uq_attribution_event_ref"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    partner_code: Mapped[str] = mapped_column(String(32), index=True)
    event: Mapped[str] = mapped_column(String(16))  # lead | quote | order | activation
    journey_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    ref_id: Mapped[str] = mapped_column(String(64))
    value_inr: Mapped[int] = mapped_column(Integer, default=0)
    commission_inr: Mapped[int] = mapped_column(Integer, default=0)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class TriageAction(Base):
    __tablename__ = "partner_triage_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[str] = mapped_column(String(64), index=True)
    partner_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(16))  # whatsapp | call | assist | snooze | won | lost
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
