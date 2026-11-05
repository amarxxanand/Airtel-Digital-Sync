"""ORM models for the orders module (shared Base from app.core.db).

OWNERSHIP: orders agent. Imported by app.core.db.init_db().
Use string IDs for cross-module references (no foreign keys).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow
from app.core.ids import new_id, new_token


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ORD"))
    journey_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    quote_id: Mapped[str] = mapped_column(String(32), index=True)
    kyc_application_id: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), default="kyc_verified")
    tracking_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=new_token)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    placed_on: Mapped[date] = mapped_column(Date)
    eta_date: Mapped[date] = mapped_column(Date)
    install_slot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    install_slot_window: Mapped[str | None] = mapped_column(String(16), nullable=True)
    engineer: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    business_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    installation_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    pin_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    city: Mapped[str | None] = mapped_column(String(80), nullable=True)
    state: Mapped[str | None] = mapped_column(String(80), nullable=True)
    lines: Mapped[list] = mapped_column(JSON, default=list)
    monthly_total_inr: Mapped[int] = mapped_column(Integer, default=0)
    one_time_total_inr: Mapped[int] = mapped_column(Integer, default=0)
    partner_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)  # stored; masked on output


class OrderMilestone(Base):
    __tablename__ = "order_milestones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(32), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="upcoming")  # done | current | upcoming
    target_date: Mapped[date] = mapped_column(Date)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Notification(Base):
    __tablename__ = "order_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(32), index=True)
    channel: Mapped[str] = mapped_column(String(10))  # sms | whatsapp
    to_masked: Mapped[str] = mapped_column(String(24))
    template: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    milestone_key: Mapped[str | None] = mapped_column(String(24), nullable=True)
