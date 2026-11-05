"""ORM models for the quote module (shared Base from app.core.db).

OWNERSHIP: commerce agent. Imported by app.core.db.init_db().
Use string IDs for cross-module references (no foreign keys).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class Quote(Base):
    __tablename__ = "quotes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # 'Q-XXXXXXXX'
    journey_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    share_token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|accepted|ordered|expired
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    lines: Mapped[list] = mapped_column(JSON, default=list)  # [{product_id, quantity}]
    contract_months: Mapped[int] = mapped_column(Integer, default=12)
    monthly_subtotal_inr: Mapped[int] = mapped_column(Integer, default=0)
    monthly_total_inr: Mapped[int] = mapped_column(Integer, default=0)
    one_time_total_inr: Mapped[int] = mapped_column(Integer, default=0)
    first_bill_inr: Mapped[int] = mapped_column(Integer, default=0)
    partner_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    quote_date: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
