"""Partner attribution / commission service + dashboard + referral links.

OWNERSHIP: ml-partner agent. CONTRACT (used by advisor, quote, orders):
both contract functions are safe no-ops for unknown/empty partner codes and
never raise into the customer flow.
"""

from __future__ import annotations

import io
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.events import FUNNEL_STAGE_OF, Journey, JourneyEvent
from app.partner.models import AttributionEvent, Partner

log = logging.getLogger("app.partner")

AttributionEventName = Literal["lead", "quote", "order", "activation"]
FUNNEL_ORDER = ["Lead", "Contacted", "Needs assessed", "Quote accepted", "KYC complete", "Activated"]


def _norm(code: str | None) -> str | None:
    c = (code or "").strip().upper()
    return c or None


def partner_dict(p: Partner) -> dict:
    return {
        "code": p.code, "name": p.name, "type": p.type, "city": p.city, "state": p.state,
        "languages": list(p.languages or []), "commission_rate_pct": p.commission_rate_pct, "active": p.active,
    }


def get_partner(db: Session, code: str | None) -> Partner | None:
    c = _norm(code)
    return db.get(Partner, c) if c else None


# ---------------------------------------------------------------------------
# contract: attribution + resolve
# ---------------------------------------------------------------------------
def record_attribution(
    db: Session,
    *,
    partner_code: str | None,
    event: AttributionEventName,
    journey_id: str | None = None,
    ref_id: str | None = None,
    value_inr: int = 0,
) -> None:
    """Credit a channel partner / field rep for a digital journey event.

    Idempotent per (event, ref_id) (ref_id falls back to journey_id). Commission
    only on ``activation``: first month's recurring value x partner rate factor.
    Never raises; the caller owns the commit.
    """
    try:
        code = _norm(partner_code)
        if not code or event not in ("lead", "quote", "order", "activation"):
            return
        partner = db.get(Partner, code)
        if partner is None or not partner.active:
            return
        ref = (ref_id or journey_id or "").strip()
        if not ref:
            return
        value = int(value_inr or 0)
        if event == "activation" and value <= 0 and journey_id:
            j = db.get(Journey, journey_id)
            value = int(j.monthly_value_inr or 0) if j else 0
        commission = int(round(value * partner.commission_rate_pct / 100.0)) if event == "activation" else 0
        with db.begin_nested():
            exists = db.scalar(select(AttributionEvent.id).where(AttributionEvent.event == event, AttributionEvent.ref_id == ref))
            if exists is not None:
                return
            db.add(AttributionEvent(partner_code=code, event=event, journey_id=journey_id, ref_id=ref, value_inr=value, commission_inr=commission))
            db.flush()
    except Exception:  # never break the customer flow
        log.exception("record_attribution failed (ignored)")


def resolve_partner(code: str | None) -> dict | None:
    """Return {code, name, type, city, ...} for a known, active partner code, else None."""
    c = _norm(code)
    if not c:
        return None
    try:
        db = get_sessionmaker()()
        try:
            p = db.get(Partner, c)
            return partner_dict(p) if p and p.active else None
        finally:
            db.close()
    except Exception:
        log.exception("resolve_partner failed (ignored)")
        return None


# ---------------------------------------------------------------------------
# commissions
# ---------------------------------------------------------------------------
def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


# Retention-linked payout. In smb_leads.csv, 6-month churn is 24.6% for referral customers and 18.5% for
# channel-partner customers, against 9.6% for field sales: paying everything at activation rewards sign-ups that
# leave. So half the commission is paid at activation and half once the customer has stayed six months.
UPFRONT_SHARE = 0.5
RETENTION_DAYS = 180


def commission_split(total: int) -> tuple[int, int]:
    """(paid at activation, held for 6-month retention)."""
    upfront = int(round(total * UPFRONT_SHARE))
    return upfront, total - upfront


def _cancelled_orders(db: Session, order_ids: list[str]) -> set[str]:
    from app.orders.models import Order  # local import: orders imports this module

    if not order_ids:
        return set()
    return set(db.scalars(select(Order.id).where(Order.id.in_(order_ids), Order.status == "cancelled")))


def commissions(db: Session, partner_code: str | None, now: datetime | None = None) -> dict:
    """Earned (upfront share + retention released), held for retention, and pending (ordered, not yet activated)."""
    code = _norm(partner_code)
    now = _aware(now) or datetime.now(timezone.utc)
    q = select(AttributionEvent).order_by(AttributionEvent.ts.desc())
    if code:
        q = q.where(AttributionEvent.partner_code == code)
    events = list(db.scalars(q))
    partners = {p.code: p for p in db.scalars(select(Partner))}
    activated = {e.journey_id for e in events if e.event == "activation" and e.journey_id}
    cancelled = _cancelled_orders(db, [e.ref_id for e in events if e.event == "activation" and e.ref_id])
    earned = held = forfeited = 0
    pending = 0
    rows = []
    for e in events:
        pending_amt = 0
        status = None
        retention: dict = {}
        if e.event == "activation":
            status = "earned"
            upfront, ret = commission_split(e.commission_inr)
            due = _aware(e.ts) + timedelta(days=RETENTION_DAYS) if e.ts else None
            if e.ref_id in cancelled:
                ret_status = "forfeited"
                forfeited += ret
            elif due is not None and now >= due:
                ret_status = "released"
                earned += ret
            else:
                ret_status = "held"
                held += ret
            earned += upfront
            retention = {"upfront_inr": upfront, "retention_inr": ret, "retention_status": ret_status,
                         "retention_due": due.date().isoformat() if due else None}
        elif e.event == "order":
            if e.journey_id in activated:
                status = "converted"
            else:
                rate = partners[e.partner_code].commission_rate_pct if e.partner_code in partners else 100.0
                pending_amt = int(round(e.value_inr * rate / 100.0))
                pending += pending_amt
                status = "pending"
        rows.append({
            "event": e.event, "journey_id": e.journey_id, "ref_id": e.ref_id, "value_inr": e.value_inr, "commission_inr": e.commission_inr,
            "pending_inr": pending_amt, "status": status, "ts": _aware(e.ts).isoformat() if e.ts else None, "partner_code": e.partner_code,
            **retention,
        })
    p = partners.get(code) if code else None
    return {
        "partner_code": code,
        "rate_pct": p.commission_rate_pct if p else None,
        "rule": (f"Commission = 100% of the first month's recurring value x partner rate factor: "
                 f"{UPFRONT_SHARE:.0%} paid on activation, the rest after the customer stays {RETENTION_DAYS // 30} "
                 "months (forfeited if they cancel first)."),
        "earned_inr": earned,
        "retention_held_inr": held,
        "retention_forfeited_inr": forfeited,
        "upfront_share": UPFRONT_SHARE,
        "retention_days": RETENTION_DAYS,
        "pending_inr": pending,
        "activations": sum(1 for e in events if e.event == "activation"),
        "events": rows,
    }


# ---------------------------------------------------------------------------
# dashboard
# ---------------------------------------------------------------------------
def _reached_funnel(db: Session, journeys: list[Journey]) -> dict[str, set[str]]:
    """funnel stage -> journey ids that reached at least that stage."""
    ids = [j.id for j in journeys]
    best: dict[str, int] = {j.id: FUNNEL_ORDER.index(FUNNEL_STAGE_OF.get(j.current_stage, "Contacted")) for j in journeys}
    if ids:
        for jid, stage in db.execute(select(JourneyEvent.journey_id, JourneyEvent.stage).where(JourneyEvent.journey_id.in_(ids)).distinct()):
            fs = FUNNEL_STAGE_OF.get(stage)
            if fs:
                best[jid] = max(best.get(jid, 0), FUNNEL_ORDER.index(fs))
    out: dict[str, set[str]] = {s: set() for s in FUNNEL_ORDER}
    for jid, rank in best.items():
        for i, s in enumerate(FUNNEL_ORDER):
            if rank >= i:
                out[s].add(jid)
    return out


def _funnel_rows(counts: list[int]) -> list[dict]:
    rows, prev = [], None
    total = counts[0] if counts else 0
    for s, n in zip(FUNNEL_ORDER, counts):
        rows.append({"stage": s, "count": n, "pct_of_previous": None if prev in (None, 0) else round(n / prev * 100, 1),
                     "cumulative_pct": round(n / total * 100, 2) if total else 0.0})
        prev = n
    return rows


def historical_funnel(city: str | None = None) -> list[dict]:
    from app.core.data import leads_df
    from app.ml.insights import STAGE_ORDER

    df = leads_df()
    if city:
        df = df[df["city"].str.lower() == city.lower()]
    rank = df["stage_reached"].map({s: i for i, s in enumerate(STAGE_ORDER)})
    return _funnel_rows([int((rank >= i).sum()) for i in range(len(STAGE_ORDER))])


def dashboard(db: Session, partner_code: str | None = None) -> dict:
    code = _norm(partner_code)
    partner = get_partner(db, code) if code else None
    q = select(Journey)
    if code:
        q = q.where(Journey.partner_code == code)
    journeys = list(db.scalars(q))
    reached = _reached_funnel(db, journeys)
    digital_counts = [len(reached[s]) for s in FUNNEL_ORDER]
    quotes = sum(1 for j in journeys if j.quote_id)
    orders = sum(1 for j in journeys if j.order_id)
    activations = digital_counts[-1]
    # average time lead -> activation (hours) over activated journeys
    act_ids = list(reached["Activated"])
    avg_hours = None
    if act_ids:
        created = {j.id: _aware(j.created_at) for j in journeys}
        spans = []
        for jid, ts in db.execute(select(JourneyEvent.journey_id, func.min(JourneyEvent.ts)).where(JourneyEvent.journey_id.in_(act_ids), JourneyEvent.stage == "activated").group_by(JourneyEvent.journey_id)):
            if created.get(jid) and ts:
                spans.append((_aware(ts) - created[jid]).total_seconds() / 3600)
        avg_hours = round(sum(spans) / len(spans), 1) if spans else None
    comm = commissions(db, code)
    hist = historical_funnel(partner.city if partner else None)
    hist_full = historical_funnel(None)
    digital = _funnel_rows(digital_counts)
    for d, h in zip(digital, hist_full):
        d["historical_cumulative_pct"] = h["cumulative_pct"]
    return {
        "partner": partner_dict(partner) if partner else None,
        "scope": code or "all",
        "kpis": {
            "digital_journeys": len(journeys),
            "quotes": quotes,
            "orders": orders,
            "activations": activations,
            "conversion_pct": round(activations / len(journeys) * 100, 2) if journeys else 0.0,
            "historical_conversion_pct": hist_full[-1]["cumulative_pct"],
            "avg_hours_to_activation": avg_hours,
            "historical_avg_days_to_activation": 17.6,
            "commission_earned_inr": comm["earned_inr"],
            "commission_retention_held_inr": comm["retention_held_inr"],
            "commission_pending_inr": comm["pending_inr"],
        },
        "digital_funnel": digital,
        "historical_funnel": hist_full,
        "territory_funnel": hist if partner and partner.city else None,
        "territory": partner.city if partner else None,
    }


def funnel(db: Session, partner_code: str | None = None) -> dict:
    d = dashboard(db, partner_code)
    return {"scope": d["scope"], "digital_funnel": d["digital_funnel"], "historical_funnel": d["historical_funnel"], "territory_funnel": d["territory_funnel"]}


# ---------------------------------------------------------------------------
# referral link + QR
# ---------------------------------------------------------------------------
def referral_link(db: Session, partner_code: str) -> dict | None:
    p = get_partner(db, partner_code)
    if p is None:
        return None
    import qrcode
    import qrcode.image.svg

    url = f"{get_settings().public_base_url.rstrip('/')}/?ref={p.code}"
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode("utf-8")
    svg = re.sub(r"^<\?xml[^>]*\?>\s*", "", svg)  # inline-ready: no prolog, scalable (CSS sets the size)
    svg = re.sub(r'(<svg[^>]*?) width="[^"]*" height="[^"]*"', r"\1", svg, count=1)
    return {"partner_code": p.code, "partner_name": p.name, "url": url, "qr_svg": svg}
