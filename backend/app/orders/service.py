"""Order management + provisioning tracker.

OWNERSHIP: orders agent. CONTRACT (used by advisor/whatsapp/partner):
``create_order`` and ``get_order_summary_by_token`` (plus tracker helpers below).
Cross-module calls go through module attributes so tests can monkeypatch them.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import business_now, business_today
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.events import get_journey, track_event, update_journey
from app.core.privacy import mask_phone
from app.orders import i18n, sla
from app.orders.models import Notification, Order, OrderMilestone
from app.partner import service as partner_service
from app.quote import service as quote_service
from app.kyc import service as kyc_service
from app.schemas.orders import (
    SUPPORT_NOTE,
    EngineerOut,
    InstallSlotOut,
    MilestoneOut,
    NotificationOut,
    OrderLineOut,
    OrderSummary,
    SlotsOut,
    TrackerOut,
)

log = logging.getLogger("app.orders")
_DIGITS = str.maketrans("abcdef", "123456")

_ENGINEERS: dict[str, list[str]] = {
    "default": ["Ravi Kumar", "Imran Sheikh", "Suresh Naidu", "Deepak Verma", "Anita Rao", "Mohan Pillai", "Farhan Qureshi", "Lakshmi Iyer"],
}


# ------------------------------------------------------------------ helpers
def _tracking_url(token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/track/?t={token}"


def _summary(o: Order) -> OrderSummary:
    return OrderSummary(
        order_id=o.id,
        journey_id=o.journey_id,
        quote_id=o.quote_id,
        kyc_application_id=o.kyc_application_id,
        status=o.status,  # type: ignore[arg-type]
        tracking_token=o.tracking_token,
        tracking_url=_tracking_url(o.tracking_token),
        eta_date=o.eta_date,
        created_at=o.created_at,
    )


def make_engineer(city: str | None) -> dict[str, Any]:
    """Deterministic fictional field engineer for a city."""
    key = (city or "unknown").strip().lower()
    h = int(hashlib.sha256(key.encode()).hexdigest(), 16)
    names = _ENGINEERS["default"]
    name = names[h % len(names)]
    parts = name.split()
    return {
        "name": name,
        "badge_id": f"ACC-ENG-{1000 + (h >> 8) % 9000}",
        "phone_masked": f"{9 if (h >> 20) % 2 else 8}{(h >> 24) % 10}******{(h >> 40) % 100:02d}",
        "rating": round(4.5 + ((h >> 16) % 5) / 10, 1),
        "initials": "".join(p[0] for p in parts[:2]).upper(),
    }


def _milestones(db: Session, order_id: str) -> list[OrderMilestone]:
    return list(db.scalars(select(OrderMilestone).where(OrderMilestone.order_id == order_id).order_by(OrderMilestone.seq)))


def _get(db: Session, order_id: str) -> Order | None:
    return db.get(Order, order_id)


def _by_token(db: Session, token: str) -> Order | None:
    return db.scalar(select(Order).where(Order.tracking_token == token))


def _slot_label(d: date, w: str) -> str:
    return f"{d.strftime('%a %d %b')}, {w}"


def _sync_status(o: Order, ms: list[OrderMilestone]) -> None:
    # status = last completed milestone ('activated' only once handover is done)
    o.status = [m for m in ms if m.status == "done"][-1].key


# ------------------------------------------------------------ notifications
_TEMPLATES: dict[str, str] = {  # template key -> WhatsApp template name (bodies live in app/orders/i18n.py)
    "order_confirmed": "order_confirmed_v1",
    "placed": "order_milestone_v1",
    "kyc_verified": "order_milestone_v1",
    "feasibility": "order_milestone_v1",
    "dispatch": "order_milestone_v1",
    "installation": "order_milestone_v1",
    "activated": "service_activated_v1",
    "rescheduled": "install_rescheduled_v1",
}


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite drops tzinfo on read; business timestamps are stored in UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def _journey_lang(db: Session, o: Order) -> str:
    j = get_journey(db, o.journey_id)
    return i18n.norm_lang(j.language if j is not None else None)


def _notify(db: Session, o: Order, template_key: str, milestone_key: str | None = None) -> None:
    """Create one SMS + one WhatsApp notification (simulated, provider-shaped payloads)."""
    wa_name = _TEMPLATES[template_key]
    lang = _journey_lang(db, o)
    tpl_params = {
        "business": o.business_name,
        "order_id": o.id,
        "eta": o.eta_date.strftime("%d %b %Y"),
        "url": _tracking_url(o.tracking_token),
        "slot": _slot_label(o.install_slot_date, o.install_slot_window or "") if o.install_slot_date else None,
    }
    text = i18n.render_notification(lang, template_key, tpl_params)
    tpl = {"key": template_key, "params": tpl_params, "lang": lang}
    to_masked = mask_phone(o.contact_phone) if o.contact_phone else "**********"
    now = business_now()
    params = [
        {"type": "text", "text": o.id},
        {"type": "text", "text": o.eta_date.isoformat()},
        {"type": "text", "text": _tracking_url(o.tracking_token)},
    ]
    wa_payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": f"91{to_masked}",
        "type": "template",
        "template": {
            "name": wa_name,
            "language": {"code": lang},
            "components": [{"type": "body", "parameters": params}],
        },
        "preview_text": text,
        "tpl": tpl,
    }
    sms_payload = {
        "sender_id": "ACCELB",
        "dlt_entity_id": "1101000000000000001",
        "dlt_template_id": "1107" + hashlib.md5(template_key.encode()).hexdigest()[:12].translate(_DIGITS),
        "category": "service_implicit",
        "to": f"91{to_masked}",
        "message": text,
        "tpl": tpl,
    }
    db.add(Notification(order_id=o.id, channel="whatsapp", to_masked=to_masked, template=wa_name, payload=wa_payload, milestone_key=milestone_key, created_at=now))
    db.add(Notification(order_id=o.id, channel="sms", to_masked=to_masked, template=f"DLT_{template_key}", payload=sms_payload, milestone_key=milestone_key, created_at=now))
    db.flush()


def _notif_out(n: Notification, with_payload: bool = False, lang: str | None = None) -> NotificationOut:
    p = n.payload or {}
    msg = p.get("message") or p.get("preview_text") or ""
    tpl = p.get("tpl")
    if lang and isinstance(tpl, dict) and tpl.get("key") in _TEMPLATES:  # re-render in the requested language
        msg = i18n.render_notification(lang, tpl["key"], tpl.get("params") or {})
    return NotificationOut(
        id=n.id, channel=n.channel, to_masked=n.to_masked, template=n.template,  # type: ignore[arg-type]
        milestone_key=n.milestone_key, message=msg, created_at=_aware(n.created_at),
        payload=p if with_payload else None,
    )


def list_notifications(db: Session, order_id: str, with_payload: bool = True, lang: str | None = None) -> list[NotificationOut]:
    rows = db.scalars(
        select(Notification).where(Notification.order_id == order_id).order_by(Notification.created_at.desc(), Notification.id.desc())
    )
    return [_notif_out(n, with_payload, lang) for n in rows]


# ------------------------------------------------------------- slot logic
def _earliest_slot_date(db: Session, o: Order) -> date:
    feas = next((m.target_date for m in _milestones(db, o.id) if m.key == "feasibility"), o.placed_on)
    return max(feas, business_today() + timedelta(days=1))


def _apply_slot(db: Session, o: Order, d: date, window: str) -> None:
    """Set the slot and push installation/activation targets later if needed."""
    o.install_slot_date, o.install_slot_window = d, window
    ms = {m.key: m for m in _milestones(db, o.id)}
    inst, act = ms["installation"], ms["activated"]
    if d > inst.target_date and inst.status != "done":
        inst.target_date = d
    if act.target_date <= inst.target_date and act.status != "done":
        act.target_date = inst.target_date + timedelta(days=1)
    if act.target_date > o.eta_date:
        o.eta_date = act.target_date


def get_slots(db: Session, token: str) -> SlotsOut:
    o = _require_token(db, token)
    cur = _slot_out(o.install_slot_date, o.install_slot_window) if o.install_slot_date else None
    if o.status in ("installation", "activated"):
        return SlotsOut(current=cur, slots=[])
    opts = sla.slot_options(_earliest_slot_date(db, o))
    return SlotsOut(current=cur, slots=[_slot_out(d, w) for d, w in opts])


def _slot_out(d: date | None, w: str | None) -> InstallSlotOut | None:
    if d is None or w is None:
        return None
    return InstallSlotOut(date=d, window=w, slot_id=sla.slot_id(d, w), label=_slot_label(d, w))  # type: ignore[arg-type]


def reschedule(db: Session, token: str, slot_id: str, lang: str | None = None) -> TrackerOut:
    o = _require_token(db, token)
    if o.status in ("installation", "activated", "cancelled"):
        raise HTTPException(409, f"Installation can no longer be rescheduled (order is {o.status}).")
    parsed = sla.parse_slot_id(slot_id)
    if parsed is None:
        raise HTTPException(422, "Invalid slot_id; expected '<YYYY-MM-DD>_<HHMM>' from the slots list.")
    if parsed not in sla.slot_options(_earliest_slot_date(db, o)):
        raise HTTPException(409, "That slot is not available; pick one from the offered slots.")
    _apply_slot(db, o, *parsed)
    _notify(db, o, "rescheduled", "installation")
    track_event(db, o.journey_id, "milestone", "install_rescheduled", {"order_id": o.id, "slot": slot_id}, stage_detail=None)
    db.commit()
    return get_tracker(db, token, lang)


# ---------------------------------------------------------------- creation
def _reject(reason: str) -> HTTPException:
    return HTTPException(status_code=409, detail=reason)


def create_order(
    db: Session,
    *,
    quote_id: str,
    kyc_application_id: str,
    contact_phone: str | None = None,
    preferred_slot: str | None = None,
) -> OrderSummary:
    """Create an order from an accepted quote + APPROVED KYC application (idempotent per quote)."""
    existing = db.scalar(select(Order).where(Order.quote_id == quote_id))
    if existing is not None:
        if existing.kyc_application_id != kyc_application_id:
            raise _reject("This quote already has an order placed with a different KYC application.")
        return _summary(existing)

    quote = quote_service.get_quote(db, quote_id)
    if quote is None:
        raise HTTPException(404, f"Quote {quote_id} not found.")
    if quote.status == "expired":
        raise _reject("Quote has expired; please request a fresh quote.")
    if quote.status == "ordered":
        raise _reject("Quote is already ordered.")
    if quote.status == "draft":
        if not quote.valid:
            raise _reject("Quote has unresolved eligibility issues and cannot be accepted; please fix the cart first.")
        quote = quote_service.accept_quote(db, quote_id)
    if quote.status != "accepted":
        raise _reject(f"Quote must be accepted before ordering (status: {quote.status}).")

    kyc = kyc_service.get_application_summary(db, kyc_application_id)
    if kyc is None:
        raise HTTPException(404, f"KYC application {kyc_application_id} not found.")
    if kyc.decision != "APPROVED":
        why = f" ({'; '.join(kyc.decision_reasons)})" if kyc.decision_reasons else ""
        raise _reject(f"KYC must be APPROVED before an order can be placed (current decision: {kyc.decision}){why}.")
    if kyc.quote_id and kyc.quote_id != quote_id:
        raise _reject("KYC application belongs to a different quote.")

    today = business_today()
    plan = sla.build_plan(today, [ln.install_days for ln in quote.lines])
    journey_id = quote.journey_id or kyc.journey_id
    city = kyc.city or quote.profile.city

    o = Order(
        journey_id=journey_id,
        quote_id=quote_id,
        kyc_application_id=kyc_application_id,
        status="kyc_verified",
        placed_on=today,
        eta_date=plan.eta,
        engineer=make_engineer(city),
        business_name=kyc.business_name or quote.profile.business_name,
        installation_address=kyc.installation_address,
        pin_code=kyc.pin_code,
        city=city,
        state=kyc.state or quote.profile.state,
        lines=[
            {k: v for k, v in ln.model_dump().items() if k in OrderLineOut.model_fields}
            for ln in quote.lines
        ],
        monthly_total_inr=quote.monthly_total_inr,
        one_time_total_inr=quote.one_time_total_inr,
        partner_code=quote.partner_code,
        contact_phone=contact_phone,
    )
    db.add(o)
    db.flush()

    now = business_now()
    for i, (key, title, desc) in enumerate(sla.MILESTONES):
        state = "done" if i < 2 else ("current" if i == 2 else "upcoming")
        db.add(
            OrderMilestone(
                order_id=o.id, seq=i + 1, key=key, title=title, description=desc, status=state,
                target_date=plan.targets[key], completed_at=now if state == "done" else None,
            )
        )
    db.flush()

    # Default slot = installation target (never on a Sunday), morning window.
    wanted = (plan.targets["installation"], sla.WINDOWS[0])
    if preferred_slot:
        p = sla.parse_slot_id(preferred_slot)
        if p is None:
            try:
                p = (date.fromisoformat(preferred_slot[:10]), sla.WINDOWS[0])
            except ValueError:
                p = None
        if p is not None and p[0] >= today:
            wanted = p
    _apply_slot(db, o, sla.next_working_day(wanted[0]), wanted[1])

    _notify(db, o, "order_confirmed", "placed")
    _notify(db, o, "kyc_verified", "kyc_verified")

    track_event(db, journey_id, "order_placed", "order_placed",
                {"order_id": o.id, "eta_date": o.eta_date.isoformat(), "monthly_total_inr": o.monthly_total_inr})
    update_journey(db, journey_id, order_id=o.id, contact_phone=contact_phone, monthly_value_inr=o.monthly_total_inr)
    quote_service.mark_quote_ordered(db, quote_id)
    db.commit()

    try:
        partner_service.record_attribution(
            db, partner_code=o.partner_code, event="order", journey_id=journey_id, ref_id=o.id, value_inr=o.monthly_total_inr
        )
        db.commit()
    except Exception:  # attribution must never break an order
        db.rollback()
        log.warning("attribution failed for order %s", o.id, exc_info=True)
    return _summary(o)


# -------------------------------------------------------------- progression
def advance_order(db: Session, order_id: str) -> TrackerOut:
    """Simulate the next provisioning milestone (demo)."""
    o = _get(db, order_id)
    if o is None:
        raise HTTPException(404, "Order not found.")
    ms = _milestones(db, o.id)
    cur = next((m for m in ms if m.status == "current"), None)
    if cur is None:
        raise HTTPException(409, "Order is already activated; nothing to advance.")
    cur.status, cur.completed_at = "done", business_now()
    nxt = next((m for m in ms if m.seq == cur.seq + 1), None)
    if nxt is not None:
        nxt.status = "current"
    _sync_status(o, ms)
    _notify(db, o, cur.key, cur.key)
    if cur.key == "activated":
        track_event(db, o.journey_id, "activated", "service_activated", {"order_id": o.id}, actor="system")
        db.flush()
        try:
            partner_service.record_attribution(
                db, partner_code=o.partner_code, event="activation", journey_id=o.journey_id, ref_id=o.id, value_inr=o.monthly_total_inr
            )
        except Exception:
            log.warning("activation attribution failed for %s", o.id, exc_info=True)
    else:
        track_event(db, o.journey_id, "milestone", f"milestone_{cur.key}", {"order_id": o.id, "milestone": cur.key}, actor="system")
    db.commit()
    return get_tracker(db, o.tracking_token)


# ------------------------------------------------------------------ queries
def _require_token(db: Session, token: str) -> Order:
    o = _by_token(db, token)
    if o is None:
        raise HTTPException(404, "Tracking link not found.")
    return o


def get_order_summary_by_token(db: Session, tracking_token: str) -> OrderSummary | None:
    o = _by_token(db, tracking_token)
    return _summary(o) if o else None


def get_tracker(db: Session, token: str, lang: str | None = None) -> TrackerOut:
    o = _require_token(db, token)
    lang = i18n.norm_lang(lang) if lang else _journey_lang(db, o)
    ms = _milestones(db, o.id)
    done = sum(1 for m in ms if m.status == "done")
    today = business_today()
    activated = o.status == "activated"
    eng = EngineerOut(**o.engineer) if o.engineer else None
    return TrackerOut(
        order_id=o.id,
        journey_id=o.journey_id,
        quote_id=o.quote_id,
        kyc_application_id=o.kyc_application_id,
        status=o.status,  # type: ignore[arg-type]
        placed_on=o.placed_on,
        eta_date=o.eta_date,
        days_remaining=0 if activated else max((o.eta_date - today).days, 0),
        progress_pct=round(done * 100 / max(len(ms), 1)),
        business_name=o.business_name,
        contact_phone_masked=mask_phone(o.contact_phone),
        installation_address=o.installation_address,
        city=o.city,
        milestones=[
            MilestoneOut(
                seq=m.seq, key=m.key, status=m.status,  # type: ignore[arg-type]
                title=(i18n.milestone_text(lang, m.key) or (m.title, m.description))[0],
                description=(i18n.milestone_text(lang, m.key) or (m.title, m.description))[1],
                target_date=m.target_date, completed_at=_aware(m.completed_at),
                progress_pct={"done": 100, "current": 50}.get(m.status, 0),
            )
            for m in ms
        ],
        engineer=eng,
        install_slot=_slot_out(o.install_slot_date, o.install_slot_window),
        can_reschedule=o.status in ("kyc_verified", "feasibility", "dispatch"),
        lines=[OrderLineOut(**ln) for ln in (o.lines or [])],
        monthly_total_inr=o.monthly_total_inr,
        one_time_total_inr=o.one_time_total_inr,
        notifications=list_notifications(db, o.id, with_payload=False, lang=lang),
        tracking_url=_tracking_url(o.tracking_token),
        support_note=SUPPORT_NOTE,
    )


def get_order(db: Session, order_id: str) -> Order | None:
    return _get(db, order_id)
