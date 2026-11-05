"""HTTP routes for the partner module. OWNERSHIP: ml-partner agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.partner import service, triage
from app.partner.models import Partner

router = APIRouter(prefix="/api/v1/partner", tags=["partner"])


class ActionIn(BaseModel):
    action: str
    note: str | None = None
    partner_code: str | None = None


def _require_partner(db: Session, code: str | None) -> None:
    if code and service.get_partner(db, code) is None:
        raise HTTPException(status_code=404, detail="Unknown partner code")


@router.get("/partners")
def list_partners(db: Session = Depends(get_db)) -> dict:
    ps = list(db.scalars(select(Partner).order_by(Partner.code)))
    return {"partners": [service.partner_dict(p) for p in ps]}


@router.get("/partners/{code}")
def get_partner(code: str, db: Session = Depends(get_db)) -> dict:
    p = service.get_partner(db, code)
    if p is None:
        raise HTTPException(status_code=404, detail="Unknown partner code")
    return service.partner_dict(p)


@router.get("/dashboard")
def dashboard(partner_code: str | None = None, db: Session = Depends(get_db)) -> dict:
    _require_partner(db, partner_code)
    return service.dashboard(db, partner_code)


@router.get("/funnel")
def funnel(partner_code: str | None = None, db: Session = Depends(get_db)) -> dict:
    _require_partner(db, partner_code)
    return service.funnel(db, partner_code)


@router.get("/commissions")
def commissions(partner_code: str | None = None, db: Session = Depends(get_db)) -> dict:
    _require_partner(db, partner_code)
    return service.commissions(db, partner_code)


@router.get("/referral-link")
def referral_link(partner_code: str, db: Session = Depends(get_db)) -> dict:
    out = service.referral_link(db, partner_code)
    if out is None:
        raise HTTPException(status_code=404, detail="Unknown partner code")
    return out


@router.get("/triage")
def get_triage(
    partner_code: str | None = None,
    segment: str | None = None,
    city: str | None = None,
    tier: int | None = Query(default=None, ge=1, le=2),
    source: str = Query(default="all", pattern="^(all|live|historical)$"),
    risk_tier: str | None = None,
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    idle_minutes: float | None = Query(default=None, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    _require_partner(db, partner_code)
    return triage.triage_queue(db, partner_code=partner_code, segment=segment, city=city, tier=tier, source=source,
                               risk_tier=risk_tier, limit=limit, offset=offset, idle_minutes=idle_minutes)


@router.post("/triage/{item_id}/action")
def triage_action(item_id: str, body: ActionIn, db: Session = Depends(get_db)) -> dict:
    _require_partner(db, body.partner_code)
    try:
        return triage.record_action(db, item_id, body.action, body.partner_code, body.note)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/demo/seed")
def seed_demo(x_admin_token: str | None = Header(default=None), token: str | None = None, db: Session = Depends(get_db)) -> dict:
    """Seed a few demo journeys (stalled + activated) for the portal. Admin token required."""
    if (x_admin_token or token) != get_settings().admin_token:
        raise HTTPException(status_code=403, detail="Admin token required")
    from app.partner.demo_seed import seed_demo_journeys

    return seed_demo_journeys(db)
