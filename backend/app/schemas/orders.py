"""Order contracts. OWNERSHIP: orders module. Additive changes only."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

OrderStatus = Literal[
    "placed", "kyc_verified", "feasibility", "dispatch", "installation", "activated", "cancelled"
]


class OrderSummary(BaseModel):
    order_id: str
    journey_id: str | None = None
    quote_id: str
    kyc_application_id: str
    status: OrderStatus
    tracking_token: str
    tracking_url: str
    eta_date: date
    created_at: datetime


# ---- Tracker contracts (additive) -------------------------------------------------

MilestoneKey = Literal["placed", "kyc_verified", "feasibility", "dispatch", "installation", "activated"]
MilestoneState = Literal["done", "current", "upcoming"]
InstallWindow = Literal["09:00-12:00", "12:00-15:00", "15:00-18:00"]

SUPPORT_NOTE = "No need to call - every update arrives on WhatsApp/SMS."


class MilestoneOut(BaseModel):
    seq: int
    key: MilestoneKey
    title: str
    description: str
    status: MilestoneState
    target_date: date
    completed_at: datetime | None = None
    progress_pct: int = 0  # 100 done, 50 current, 0 upcoming


class EngineerOut(BaseModel):
    name: str
    badge_id: str
    phone_masked: str
    rating: float
    initials: str


class InstallSlotOut(BaseModel):
    date: date
    window: InstallWindow
    slot_id: str  # '<YYYY-MM-DD>_<HHMM>' e.g. '2026-07-20_0900'
    label: str | None = None


class NotificationOut(BaseModel):
    id: int
    channel: Literal["sms", "whatsapp"]
    to_masked: str
    template: str
    milestone_key: str | None = None
    message: str
    created_at: datetime
    payload: dict | None = None  # raw Cloud-API / DLT payload (admin view only)


class OrderLineOut(BaseModel):
    product_id: str
    product_name: str
    category: str
    quantity: int
    unit: str
    monthly_inr: int
    one_time_inr: int
    install_days: int


class TrackerOut(BaseModel):
    order_id: str
    journey_id: str | None = None
    quote_id: str
    kyc_application_id: str
    status: OrderStatus
    placed_on: date
    eta_date: date
    days_remaining: int
    progress_pct: int
    business_name: str | None = None
    contact_phone_masked: str | None = None
    installation_address: str | None = None
    city: str | None = None
    milestones: list[MilestoneOut]
    engineer: EngineerOut | None = None
    install_slot: InstallSlotOut | None = None
    can_reschedule: bool = True
    lines: list[OrderLineOut]
    monthly_total_inr: int
    one_time_total_inr: int
    notifications: list[NotificationOut]  # newest first
    tracking_url: str
    support_note: str = SUPPORT_NOTE


class SlotsOut(BaseModel):
    current: InstallSlotOut | None = None
    slots: list[InstallSlotOut]


class RescheduleIn(BaseModel):
    slot_id: str
