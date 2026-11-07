"""Quote pricing + persistence.

OWNERSHIP: commerce agent. CONTRACT (used by advisor, orders, whatsapp, partner):
price_cart / create_quote / get_quote / accept_quote / mark_quote_ordered.
Errors: QuoteNotFound (LookupError) and QuoteStateError (ValueError).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.advisor.i18n_lookup import localized_reason
from app.catalogue.eligibility import check_eligibility, has_errors, merge_lines
from app.catalogue.recommender import REASONS
from app.catalogue.segments import classify_detail, lookup_city
from app.core.clock import business_today
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.events import track_event, update_journey
from app.core.ids import new_id, new_token
from app.core.data import get_product
from app.quote.models import Quote
from app.quote.pricing import GST_RATE, compute_totals, list_unit_price, term_unit_price
from app.schemas.commerce import QuoteLineOut, QuoteOut, TermOption
from app.schemas.common import BusinessProfile, CartLine, EligibilityIssue

log = logging.getLogger("app.quote")

VALIDITY_DAYS = 15
CONTRACT_OPTIONS = (1, 3, 6, 12, 24)  # same list as the frontend contract picker


def term_monthly(lines: list[QuoteLineOut], contract_months: int) -> int:
    """Monthly charge of the lines on a given contract length, before GST."""
    total = 0
    for ln in lines:
        p = get_product(ln.product_id)
        total += term_unit_price(p.price_min_inr, p.price_max_inr, contract_months) * ln.quantity
    return total


class QuoteNotFound(LookupError):
    pass


class QuoteStateError(ValueError):
    pass


def share_url(token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/q/?t={token}"


def normalize_profile(profile: BusinessProfile) -> BusinessProfile:
    """Fill derivable fields (segment, city tier/state, canonical city) without guessing."""
    upd: dict = {}
    info = lookup_city(profile.city)
    if info:
        upd["city"] = info["city"]
        if profile.city_tier is None:
            upd["city_tier"] = info["tier"]
        if not profile.state:
            upd["state"] = info["state"]
    if profile.segment is None and profile.business_type:
        upd["segment"] = classify_detail(profile.business_type)["segment"]
    seg = upd.get("segment", profile.segment)
    if seg in ("micro", "prof") and (profile.num_sites or 1) >= 3:
        upd["segment"] = "multi"
    return profile.model_copy(update=upd) if upd else profile


def _build(
    profile: BusinessProfile,
    lines: list[CartLine],
    contract_months: int | None,
    partner_code: str | None,
    *,
    quote_id: str = "PREVIEW",
    share_token: str = "",
    status: str = "draft",
    journey_id: str | None = None,
    created_at: datetime | None = None,
    quote_date: date | None = None,
    valid_until: date | None = None,
    language: str | None = None,
) -> QuoteOut:
    profile = normalize_profile(profile)
    merged = merge_lines(lines)
    issues: list[EligibilityIssue] = list(check_eligibility(profile, merged))
    out_lines: list[QuoteLineOut] = []
    for ln in merged:
        p = get_product(ln.product_id)
        if p is None:
            continue
        rkey, rtext = REASONS.get(p.product_id, (None, None))
        unit = list_unit_price(p.price_min_inr, p.price_max_inr)
        out_lines.append(QuoteLineOut(
            product_id=p.product_id, product_name=p.product_name, category=p.category, unit=p.unit,
            quantity=ln.quantity, unit_price_inr=unit, monthly_inr=unit * ln.quantity,
            one_time_inr=p.setup_fee_inr * ln.quantity, min_contract_months=p.min_contract_months,
            install_days=p.install_days, reason=localized_reason(f"reason.{rkey}" if rkey else None, p.product_id, language, rtext),
            reason_key=f"reason.{rkey}" if rkey else None,
        ))
    if not merged:
        issues.append(EligibilityIssue(product_id="-", code="EMPTY_CART",
                                       message="Add at least one product to get a price."))

    required = max((ln.min_contract_months for ln in out_lines), default=1)
    contract = contract_months or required
    if contract < required:
        driver = max(out_lines, key=lambda ln: ln.min_contract_months)
        issues.append(EligibilityIssue(
            product_id=driver.product_id, code="CONTRACT_TOO_SHORT", severity="warning",
            message=(f"{driver.product_name} needs a minimum {required}-month contract, so your plan was set to "
                     f"{required} months instead of {contract}."),
        ))
        contract = required

    list_monthly = sum(ln.monthly_inr for ln in out_lines)
    t = compute_totals(list_monthly, sum(ln.one_time_inr for ln in out_lines), contract,
                       term_monthly(out_lines, contract))
    terms = []
    for m in CONTRACT_OPTIONS:
        if m < required:
            continue
        after = term_monthly(out_lines, m)
        terms.append(TermOption(months=m, monthly_after_discount_inr=after,
                                discount_pct=round((list_monthly - after) / list_monthly, 4) if list_monthly else 0.0))
    note = None
    if t.discount:
        note = f"{round(t.discount_pct * 100)}% off list price for a {contract}-month plan (never below the catalogue floor)."
    elif terms and terms[-1].discount_pct:
        note = (f"Choose a 24-month plan to pay the lowest catalogue price: Rs {terms[-1].monthly_after_discount_inr:,}/month "
                f"before GST ({round(terms[-1].discount_pct * 100)}% off).")
    today = quote_date or business_today()
    return QuoteOut(
        quote_id=quote_id, journey_id=journey_id, share_token=share_token, status=status,  # type: ignore[arg-type]
        profile=profile, lines=out_lines, contract_months=contract, min_contract_months_required=required,
        monthly_subtotal_inr=t.monthly_subtotal, discount_pct=t.discount_pct, discount_inr=t.discount,
        monthly_after_discount_inr=t.monthly_after_discount, gst_rate=GST_RATE, monthly_gst_inr=t.monthly_gst,
        monthly_total_inr=t.monthly_total, one_time_subtotal_inr=t.one_time_subtotal,
        one_time_gst_inr=t.one_time_gst, one_time_total_inr=t.one_time_total, first_bill_inr=t.first_bill,
        total_contract_value_inr=t.total_contract_value,
        install_eta_days=max((ln.install_days for ln in out_lines), default=0),
        issues=issues, valid=not has_errors(issues), partner_code=partner_code or None,
        created_at=created_at or utcnow(), valid_until=valid_until or (today + timedelta(days=VALIDITY_DAYS)),
        quote_date=today, share_url=share_url(share_token) if share_token else None, discount_note=note,
        term_options=terms,
    )


def price_cart(
    profile: BusinessProfile,
    lines: list[CartLine],
    contract_months: int | None = None,
    partner_code: str | None = None,
    language: str | None = None,
) -> QuoteOut:
    """Pure pricing of a cart (not persisted; quote_id == 'PREVIEW')."""
    return _build(profile, lines, contract_months, partner_code, language=language)


def _from_row(q: Quote, language: str | None = None) -> QuoteOut:
    return _build(
        BusinessProfile.model_validate(q.profile or {}),
        [CartLine(**ln) for ln in (q.lines or [])],
        q.contract_months, q.partner_code, quote_id=q.id, share_token=q.share_token, status=q.status,
        journey_id=q.journey_id, created_at=q.created_at, quote_date=q.quote_date, valid_until=q.valid_until,
        language=language,
    )


def _store(q: Quote, out: QuoteOut) -> None:
    q.profile = out.profile.model_dump(mode="json")
    q.lines = [{"product_id": ln.product_id, "quantity": ln.quantity} for ln in out.lines]
    q.contract_months = out.contract_months
    q.monthly_subtotal_inr = out.monthly_subtotal_inr
    q.monthly_total_inr = out.monthly_total_inr
    q.one_time_total_inr = out.one_time_total_inr
    q.first_bill_inr = out.first_bill_inr


def _journey_fields(out: QuoteOut) -> dict:
    p = out.profile
    return dict(quote_id=out.quote_id, monthly_value_inr=out.monthly_subtotal_inr, business_name=p.business_name,
                segment=p.segment, city=p.city, profile_json=p.model_dump(mode="json"))


def create_quote(
    db: Session,
    *,
    journey_id: str | None,
    profile: BusinessProfile,
    lines: list[CartLine],
    contract_months: int | None = None,
    partner_code: str | None = None,
    language: str | None = None,
) -> QuoteOut:
    """Price, validate and persist a quote; tracks 'quote_created'."""
    today = business_today()
    q = Quote(id=new_id("Q"), journey_id=journey_id or None, share_token=new_token(), status="draft",
              partner_code=partner_code or None, quote_date=today,
              valid_until=today + timedelta(days=VALIDITY_DAYS), created_at=utcnow())
    out = _build(profile, lines, contract_months, partner_code, quote_id=q.id, share_token=q.share_token,
                 journey_id=q.journey_id, created_at=q.created_at, quote_date=today, valid_until=q.valid_until,
                 language=language)
    _store(q, out)
    db.add(q)
    track_event(db, q.journey_id, "quote_created", "quote_created",
                {"quote_id": q.id, "monthly_total_inr": out.monthly_total_inr, "valid": out.valid,
                 "products": [ln.product_id for ln in out.lines], "contract_months": out.contract_months})
    update_journey(db, q.journey_id, **_journey_fields(out))
    db.commit()
    if partner_code:
        try:
            from app.partner import service as partner_service

            partner_service.record_attribution(db, partner_code=partner_code, event="quote", journey_id=q.journey_id,
                                               ref_id=q.id, value_inr=out.monthly_subtotal_inr)
            db.commit()
        except Exception:  # attribution must never break quoting
            db.rollback()
            log.warning("attribution failed for quote %s", q.id, exc_info=True)
    return out


def _row(db: Session, quote_id: str) -> Quote | None:
    q = db.get(Quote, quote_id)
    if q is not None and q.status == "draft" and business_today() > q.valid_until:
        q.status = "expired"
        db.commit()
    return q


def get_quote(db: Session, quote_id: str, language: str | None = None) -> QuoteOut | None:
    q = _row(db, quote_id)
    return _from_row(q, language) if q else None


def get_quote_by_token(db: Session, share_token: str, language: str | None = None) -> QuoteOut | None:
    q = db.scalar(select(Quote).where(Quote.share_token == share_token))
    if q is None:
        return None
    return get_quote(db, q.id, language)


def update_quote(
    db: Session,
    quote_id: str,
    *,
    lines: list[CartLine] | None = None,
    contract_months: int | None = None,
    profile: BusinessProfile | None = None,
    language: str | None = None,
) -> QuoteOut:
    """Edit a draft quote (toggles / contract length)."""
    q = _row(db, quote_id)
    if q is None:
        raise QuoteNotFound(quote_id)
    if q.status != "draft":
        raise QuoteStateError(f"Only draft quotes can be changed (status: {q.status}).")
    prof = profile or BusinessProfile.model_validate(q.profile or {})
    cart = lines if lines is not None else [CartLine(**ln) for ln in (q.lines or [])]
    out = _build(prof, cart, contract_months or q.contract_months, q.partner_code, quote_id=q.id,
                 share_token=q.share_token, journey_id=q.journey_id, created_at=q.created_at,
                 quote_date=q.quote_date, valid_until=q.valid_until, language=language)
    # requested contract shorter than required is bumped; keep the user's longer choice otherwise
    _store(q, out)
    update_journey(db, q.journey_id, **_journey_fields(out))
    db.commit()
    return out


def accept_quote(db: Session, quote_id: str, language: str | None = None) -> QuoteOut:
    """Mark accepted (must be valid); tracks 'quote_accepted'."""
    q = _row(db, quote_id)
    if q is None:
        raise QuoteNotFound(quote_id)
    if q.status in ("accepted", "ordered"):
        return _from_row(q, language)
    if q.status != "draft":
        raise QuoteStateError(f"This quote can't be accepted (status: {q.status}). Please request a fresh quote.")
    out = _from_row(q, language)
    if not out.valid:
        raise QuoteStateError("This quote has items that aren't available for your business; please fix them first.")
    q.status = "accepted"
    q.accepted_at = utcnow()
    track_event(db, q.journey_id, "quote_accepted", "quote_accepted",
                {"quote_id": q.id, "monthly_total_inr": out.monthly_total_inr})
    update_journey(db, q.journey_id, **_journey_fields(out))
    db.commit()
    return _from_row(q, language)


def mark_quote_ordered(db: Session, quote_id: str) -> None:
    """Called by orders when an order is placed from this quote (caller commits)."""
    q = db.get(Quote, quote_id)
    if q is None:
        raise QuoteNotFound(quote_id)
    q.status = "ordered"
    q.ordered_at = utcnow()
    db.flush()
