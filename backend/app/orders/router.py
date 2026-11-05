"""HTTP routes for the orders module. OWNERSHIP: orders agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.orders import service
from app.schemas.orders import NotificationOut, OrderSummary, RescheduleIn, SlotsOut, TrackerOut

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


class CreateOrderIn(BaseModel):
    quote_id: str
    kyc_application_id: str
    contact_phone: str | None = Field(default=None, max_length=20)
    preferred_slot: str | None = None


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    if not x_admin_token or x_admin_token != get_settings().admin_token:
        raise HTTPException(status_code=401, detail="Missing or invalid X-Admin-Token.")


@router.post("", response_model=OrderSummary)
def create_order(body: CreateOrderIn, db: Session = Depends(get_db)) -> OrderSummary:
    return service.create_order(
        db,
        quote_id=body.quote_id,
        kyc_application_id=body.kyc_application_id,
        contact_phone=body.contact_phone,
        preferred_slot=body.preferred_slot,
    )


@router.get("/track/{token}", response_model=TrackerOut)
def track(token: str, lang: str | None = Query(default=None, max_length=8), db: Session = Depends(get_db)) -> TrackerOut:
    return service.get_tracker(db, token, lang)


@router.get("/track/{token}/slots", response_model=SlotsOut)
def slots(token: str, db: Session = Depends(get_db)) -> SlotsOut:
    return service.get_slots(db, token)


@router.post("/track/{token}/reschedule", response_model=TrackerOut)
def reschedule(token: str, body: RescheduleIn, lang: str | None = Query(default=None, max_length=8),
               db: Session = Depends(get_db)) -> TrackerOut:
    return service.reschedule(db, token, body.slot_id, lang)


@router.post("/{order_id}/advance", response_model=TrackerOut, dependencies=[Depends(require_admin)])
def advance(order_id: str, db: Session = Depends(get_db)) -> TrackerOut:
    return service.advance_order(db, order_id)


@router.get("/{order_id}/notifications", response_model=list[NotificationOut], dependencies=[Depends(require_admin)])
def notifications(order_id: str, db: Session = Depends(get_db)) -> list[NotificationOut]:
    if service.get_order(db, order_id) is None:
        raise HTTPException(404, "Order not found.")
    return service.list_notifications(db, order_id, with_payload=True)
