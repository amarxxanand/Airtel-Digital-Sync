"""Journeys + funnel events: the thread that ties advisor -> quote -> KYC ->
order -> activation together, and powers the partner triage queue.

OWNERSHIP: platform. Every module calls ``track_event`` at its milestones.

Digital stages map onto the historical funnel stages of smb_leads.csv so the
partner dashboard can compare apples to apples (see ``FUNNEL_STAGE_OF``).
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, utcnow
from app.core.ids import new_id

# Ordered digital journey stages.
STAGES: tuple[str, ...] = (
    "advisor_started",  # opened the advisor (≈ Lead / Contacted)
    "needs_assessed",  # answered discovery questions
    "recommended",  # saw a bundle recommendation
    "quote_created",
    "quote_accepted",
    "kyc_started",  # consent given
    "kyc_document_uploaded",
    "kyc_failed",  # decision REJECTED / NEEDS_REUPLOAD / MANUAL_REVIEW
    "kyc_verified",  # decision APPROVED
    "order_placed",
    "milestone",  # provisioning milestone advanced
    "activated",
)

# Digital stage -> historical funnel stage (smb_leads.csv `stage_reached`).
FUNNEL_STAGE_OF: dict[str, str] = {
    "advisor_started": "Contacted",
    "needs_assessed": "Needs assessed",
    "recommended": "Needs assessed",
    "quote_created": "Needs assessed",
    "quote_accepted": "Quote accepted",
    "kyc_started": "Quote accepted",
    "kyc_document_uploaded": "Quote accepted",
    "kyc_failed": "Quote accepted",
    "kyc_verified": "KYC complete",
    "order_placed": "KYC complete",
    "milestone": "KYC complete",
    "activated": "Activated",
}


class Journey(Base):
    __tablename__ = "journeys"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    last_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    channel: Mapped[str] = mapped_column(String(16), default="web")  # web | whatsapp | assisted | voice
    language: Mapped[str] = mapped_column(String(8), default="en")
    partner_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    sales_rep_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    business_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    segment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    city: Mapped[str | None] = mapped_column(String(80), nullable=True)
    current_stage: Mapped[str] = mapped_column(String(32), default="advisor_started", index=True)
    stage_detail: Mapped[str | None] = mapped_column(Text, nullable=True)  # e.g. "Electricity bill expired"
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | completed | dropped
    profile_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    monthly_value_inr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kyc_application_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Contact for proactive updates (purpose-limited: order notifications).
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)


class JourneyEvent(Base):
    __tablename__ = "journey_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    journey_id: Mapped[str] = mapped_column(String(32), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    stage: Mapped[str] = mapped_column(String(32))
    event: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    actor: Mapped[str] = mapped_column(String(16), default="customer")  # customer | partner | system


def create_journey(
    db: Session,
    *,
    channel: str = "web",
    language: str = "en",
    partner_code: str | None = None,
    sales_rep_id: str | None = None,
) -> Journey:
    j = Journey(
        id=new_id("J"),
        channel=channel,
        language=language,
        partner_code=(partner_code or None),
        sales_rep_id=(sales_rep_id or None),
    )
    db.add(j)
    db.flush()
    track_event(db, j.id, "advisor_started", "journey_created", {"channel": channel, "language": language})
    db.commit()
    return j


def get_journey(db: Session, journey_id: str | None) -> Journey | None:
    if not journey_id:
        return None
    return db.get(Journey, journey_id)


def _stage_rank(stage: str) -> int:
    try:
        return STAGES.index(stage)
    except ValueError:
        return -1


def track_event(
    db: Session,
    journey_id: str | None,
    stage: str,
    event: str,
    detail: dict[str, Any] | None = None,
    actor: str = "customer",
    stage_detail: str | None = None,
) -> None:
    """Record a funnel event and advance the journey's current stage.

    Never raises for an unknown journey (tracking must not break the flow).
    Caller is responsible for ``db.commit()`` (most routers commit anyway).
    """
    if not journey_id:
        return
    j = db.get(Journey, journey_id)
    if j is None:
        return
    safe_detail = json.loads(json.dumps(detail or {}, default=str))
    db.add(JourneyEvent(journey_id=journey_id, stage=stage, event=event, detail=safe_detail, actor=actor))
    now = utcnow()
    j.last_event_at = now
    # kyc_failed can be followed by a successful retry; allow moving "back" to
    # kyc_failed only from kyc stages, otherwise only move forward.
    if _stage_rank(stage) >= _stage_rank(j.current_stage) or stage == "kyc_failed":
        j.current_stage = stage
    if stage_detail is not None:
        j.stage_detail = stage_detail
    if stage == "activated":
        j.status = "completed"


def update_journey(db: Session, journey_id: str | None, **fields: Any) -> None:
    """Set denormalised journey fields (business_name, segment, city, quote_id,
    kyc_application_id, order_id, profile_json, monthly_value_inr,
    contact_phone, status, stage_detail)."""
    if not journey_id:
        return
    j = db.get(Journey, journey_id)
    if j is None:
        return
    for k, v in fields.items():
        if hasattr(j, k):
            setattr(j, k, v)


def journey_events(db: Session, journey_id: str) -> list[JourneyEvent]:
    return list(
        db.scalars(select(JourneyEvent).where(JourneyEvent.journey_id == journey_id).order_by(JourneyEvent.ts))
    )
