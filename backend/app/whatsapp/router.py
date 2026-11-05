"""HTTP routes for the whatsapp module. OWNERSHIP: advisor agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.whatsapp import service

router = APIRouter(prefix="/api/v1/whatsapp", tags=["whatsapp"])


class InboundIn(BaseModel):
    wa_id: str = Field(min_length=3, max_length=32)
    text: str | None = Field(default=None, max_length=2000)
    reply_id: str | None = Field(default=None, max_length=120)
    partner_code: str | None = None  # referral link "wa.me/...?text=ref:<code>" (simulator)


class InboundOut(BaseModel):
    messages: list[dict]


@router.post("/inbound", response_model=InboundOut)
def inbound(body: InboundIn, db: Session = Depends(get_db)) -> InboundOut:
    return InboundOut(messages=service.inbound(db, body.wa_id, text=body.text, reply_id=body.reply_id,
                                               partner_code=body.partner_code))


@router.get("/conversations/{wa_id}")
def get_conversation(wa_id: str, db: Session = Depends(get_db)) -> dict:
    return service.conversation(db, wa_id)
