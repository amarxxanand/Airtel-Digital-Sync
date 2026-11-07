"""Partner recovery queue: live stalled digital journeys + historical dropped leads.

One ranked list. Expected value = propensity x recoverability x est. monthly
value x 12 (annual contract value at stake, risk-weighted).
"""

from __future__ import annotations

import math
import os
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import quote as urlquote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import business_today  # noqa: F401  (kept for date-based rules)
from app.core.config import get_settings
from app.core.data import leads_df
from app.core.db import utcnow
from app.core.events import FUNNEL_STAGE_OF, Journey
from app.core.privacy import mask_person_name, mask_phone
from app.ml import service as ml
from app.ml.drop_reasons import category, play, recoverability
from app.ml.features import norm_language, norm_segment
from app.partner.models import Partner, TriageAction
from app.schemas.common import LANGUAGE_NAME_TO_CODE, SEGMENT_LABEL_TO_CODE

LIVE_IDLE_MINUTES = float(os.getenv("UDYAM_TRIAGE_IDLE_MINUTES", "10"))
SNOOZE_HOURS = 24
ACTIONS = ("whatsapp", "call", "assist", "snooze", "won", "lost")

# Recoverability of a LIVE journey rises with how far the customer got.
LIVE_RECOVERABILITY = {
    "advisor_started": 0.5, "needs_assessed": 0.6, "recommended": 0.65, "quote_created": 0.7, "quote_accepted": 0.8,
    "kyc_started": 0.8, "kyc_document_uploaded": 0.8, "kyc_failed": 0.85, "kyc_verified": 0.9, "order_placed": 0.9, "milestone": 0.9,
}
STAGE_LABEL = {
    "advisor_started": "Advisor", "needs_assessed": "Needs", "recommended": "Recommendation", "quote_created": "Quote",
    "quote_accepted": "Quote accepted", "kyc_started": "KYC", "kyc_document_uploaded": "KYC", "kyc_failed": "KYC",
    "kyc_verified": "KYC verified", "order_placed": "Order", "milestone": "Order",
}

WA_TEXT = {
    "en": "Hi {name}, this is {partner} from Accel Business. Pick up your bundle quote where you left off: {link}",
    "hi": "नमस्ते {name}, मैं Accel Business से {partner} बोल रहा/रही हूँ। आपका बंडल कोट जहाँ छोड़ा था वहीं से पूरा करें: {link}",
    "mr": "नमस्कार {name}, मी Accel Business कडून {partner}. तुमचा बंडल कोट जिथे थांबला तिथून पूर्ण करा: {link}",
    "gu": "નમસ્તે {name}, હું Accel Business તરફથી {partner}. તમારો બંડલ ક્વોટ જ્યાં છોડ્યો હતો ત્યાંથી પૂરો કરો: {link}",
    "ta": "வணக்கம் {name}, நான் Accel Business சார்பில் {partner}. உங்கள் பண்டில் கோட்டை நிறுத்திய இடத்திலிருந்து தொடருங்கள்: {link}",
    "te": "నమస్తే {name}, నేను Accel Business నుండి {partner}. మీ బండిల్ కోట్‌ను ఆపిన చోటి నుండి కొనసాగించండి: {link}",
    "kn": "ನಮಸ್ತೆ {name}, ನಾನು Accel Business ನಿಂದ {partner}. ನಿಮ್ಮ ಬಂಡಲ್ ಕೋಟ್ ಅನ್ನು ನಿಲ್ಲಿಸಿದ ಜಾಗದಿಂದ ಮುಂದುವರಿಸಿ: {link}",
    "bn": "নমস্কার {name}, আমি Accel Business থেকে {partner}। আপনার বান্ডল কোট যেখানে থামিয়েছিলেন সেখান থেকে চালিয়ে যান: {link}",
    "pa": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ {name}, ਮੈਂ Accel Business ਤੋਂ {partner} ਹਾਂ। ਆਪਣਾ ਬੰਡਲ ਕੋਟ ਜਿੱਥੇ ਛੱਡਿਆ ਸੀ ਉੱਥੋਂ ਪੂਰਾ ਕਰੋ: {link}",
    "ml": "നമസ്കാരം {name}, ഞാൻ Accel Business-ൽ നിന്നുള്ള {partner}. നിങ്ങളുടെ ബണ്ടിൽ ക്വോട്ട് നിർത്തിയിടത്തുനിന്ന് തുടരുക: {link}",
}

# Activation base rate by funnel stage reached (data/ground_truth/ml_baseline.json stage_model).
STAGE_BASE_RATE = {"Lead": 0.0736, "Contacted": 0.1080, "Needs assessed": 0.1864, "Quote accepted": 0.4274, "KYC complete": 0.6259}
BASE_RATE = 0.0736


def stage_adjusted(p: float, stage: str | None) -> float:
    """Re-centre the lead-time propensity on the stage's base rate (keeps the model's relative lift)."""
    base = STAGE_BASE_RATE.get(stage or "", BASE_RATE)
    p = min(max(p, 1e-4), 1 - 1e-4)
    logit = lambda x: math.log(x / (1 - x))  # noqa: E731
    z = logit(p) - logit(BASE_RATE) + logit(base)
    return 1 / (1 + math.exp(-z))


_lock = threading.RLock()
_hist_items: list[dict] | None = None
_hist_key: str | None = None
_seg_value: dict[str, int] | None = None
_city_tier: dict[str, int] | None = None


def _aware(dt: datetime | None) -> datetime:
    if dt is None:
        return utcnow()
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _segment_values() -> dict[str, int]:
    global _seg_value
    if _seg_value is None:
        df = leads_df()
        a = df[df["outcome"] == "Activated"]
        _seg_value = {s: int(g["monthly_bundle_value_inr"].median()) for s, g in a.groupby("segment")}
        _seg_value["__all__"] = int(a["monthly_bundle_value_inr"].median())
    return _seg_value


def _tier_of_city(city: str | None) -> int | None:
    global _city_tier
    if _city_tier is None:
        _city_tier = {c.lower(): int(t) for c, t in leads_df().groupby("city")["city_tier"].first().items()}
    return _city_tier.get((city or "").lower())


# ---------------------------------------------------------------------------
# links
# ---------------------------------------------------------------------------
def build_links(*, item_id: str, name: str | None, language_code: str, partner: Partner | None, partner_code: str | None,
                journey_id: str | None, lead_id: str | None, phone_masked: str | None) -> dict:
    base = get_settings().public_base_url.rstrip("/")
    ref = (partner.code if partner else partner_code) or ""
    q = f"ref={urlquote(ref)}" if ref else ""
    if journey_id:
        resume = f"{base}/advisor/?journey={journey_id}&resume=1" + (f"&{q}" if q else "")
        assist = "/advisor/?assisted=1" + (f"&ref={urlquote(ref)}" if ref else "") + f"&journey={journey_id}"
    else:
        resume = f"{base}/advisor/?lang={language_code}" + (f"&{q}" if q else "") + (f"&lead={lead_id}" if lead_id else "")
        assist = "/advisor/?assisted=1" + (f"&ref={urlquote(ref)}" if ref else "") + (f"&lead={lead_id}" if lead_id else "")
    first = (name or "").split()[0] if name else "there"
    text = WA_TEXT.get(language_code, WA_TEXT["en"]).format(name=first, partner=partner.name if partner else "your Accel advisor", link=resume)
    return {
        "whatsapp": {"url": f"https://wa.me/?text={urlquote(text)}", "message": text, "resume_link": resume},
        "call": {"href": None, "contact": phone_masked, "note": "Click-to-call goes through the partner dialer; the number is masked here."},
        "assist": {"url": assist},
    }


# ---------------------------------------------------------------------------
# items
# ---------------------------------------------------------------------------
def _factor_labels(fs) -> list[str]:
    return [f.label for f in fs]


def _historical_items() -> list[dict]:
    """All dropped historical leads, scored + valued, sorted by expected value. Cached per model version."""
    global _hist_items, _hist_key
    scores = ml.historical_scores()
    key = next(iter(scores.values())).model_version
    with _lock:
        if _hist_items is not None and _hist_key == key:
            return _hist_items
        df = leads_df()
        dropped = df[df["outcome"] == "Dropped"]
        vals = _segment_values()
        items = []
        for r in dropped.to_dict(orient="records"):
            s = scores[r["lead_id"]]
            reason = r["drop_reason"]
            rec = recoverability(reason)
            value = vals.get(r["segment"], vals["__all__"])
            p_stage = stage_adjusted(s.propensity_score, r["stage_reached"])
            ev = int(round(p_stage * rec * value * 12))
            lang = norm_language(r["preferred_language"]) or "English"
            code = LANGUAGE_NAME_TO_CODE.get(lang.lower(), "en")
            extra = [a for a in (s.recommended_action,) if any(f.feature in ("has_gstin", "regional_language") for f in s.top_risk_factors)]
            items.append({
                "id": f"hist:{r['lead_id']}", "source": "historical", "lead_id": r["lead_id"], "journey_id": None,
                "business_name": r["business_name"], "segment": r["segment"], "segment_code": SEGMENT_LABEL_TO_CODE.get(r["segment"].lower()),
                "city": r["city"], "city_tier": int(r["city_tier"]), "language": lang, "language_code": code,
                "lead_source": r["lead_source"], "stage": r["stage_reached"], "drop_reason": reason,
                "drop_point": f"{r['stage_reached']}: {reason}", "category": category(reason),
                "propensity": s.propensity_score, "stage_adjusted_propensity": round(p_stage, 4), "risk_tier": s.risk_tier,
                "top_risk_factors": _factor_labels(s.top_risk_factors), "top_positive_factors": _factor_labels(s.top_positive_factors),
                "recommended_action": play(reason), "additional_actions": extra,
                "recoverability": rec, "est_monthly_value_inr": value, "expected_value_inr": ev,
                "idle_minutes": None, "created_date": r["created_date"],
                "contact": {"name": mask_person_name(r["contact_name"]), "role": r["contact_role"], "phone_masked": None},
                "_name": r["contact_name"],
            })
        items.sort(key=lambda i: -i["expected_value_inr"])
        _hist_items, _hist_key = items, key
        return items


def _live_action(j: Journey, score) -> str:
    stage, detail = j.current_stage, (j.stage_detail or "")
    d = detail.lower()
    if stage == "kyc_failed" or "kyc" in d or "document" in d or stage in ("kyc_started", "kyc_document_uploaded"):
        base = "Resume Smart KYC with the guided re-upload" + (f" ({detail})" if detail else "") + "; assist in person if the document is the blocker"
    elif stage in ("quote_created", "quote_accepted"):
        base = "WhatsApp nudge with the quote link; if price is the blocker offer the 24-month plan (lowest catalogue price) or the AirFiber alternative"
    elif stage in ("kyc_verified", "order_placed", "milestone"):
        base = "Share the order tracker link and confirm the install slot"
    else:
        base = "WhatsApp nudge with resume link to the advisor"
    extra = ml.recommend_action(tier=score.risk_tier, risk_features=[f.feature for f in score.top_risk_factors], stage=None,
                                language=norm_language(j.language), segment=j.segment, stats=None)
    if any(f.feature in ("has_gstin", "regional_language") for f in score.top_risk_factors):
        return f"{base}. {extra}"
    return base


def _live_items(db: Session, partner: Partner | None, idle_minutes: float) -> list[dict]:
    cutoff = utcnow() - timedelta(minutes=idle_minutes)
    q = select(Journey).where(Journey.status.in_(("active", "dropped")), Journey.current_stage != "activated")
    items = []
    vals = _segment_values()
    for j in db.scalars(q):
        if _aware(j.last_event_at) > cutoff:
            continue
        if partner is not None and not (
            (j.partner_code or "").upper() == partner.code or (partner.city and (j.city or "").lower() == partner.city.lower())
        ):
            continue
        score = ml.score_journey(j)
        prof = j.profile_json or {}
        seg_label = norm_segment(j.segment or prof.get("segment"))
        rec = LIVE_RECOVERABILITY.get(j.current_stage, 0.5)
        p_stage = stage_adjusted(score.propensity_score, FUNNEL_STAGE_OF.get(j.current_stage))
        value = int(j.monthly_value_inr or vals.get(seg_label or "", vals["__all__"]))
        idle = (utcnow() - _aware(j.last_event_at)).total_seconds() / 60
        lang = norm_language(j.language) or "English"
        code = LANGUAGE_NAME_TO_CODE.get(lang.lower(), "en")
        city = j.city or prof.get("city")
        tier = prof.get("city_tier") or _tier_of_city(city)
        drop = f"{STAGE_LABEL.get(j.current_stage, j.current_stage)}: {j.stage_detail}" if j.stage_detail else f"{STAGE_LABEL.get(j.current_stage, j.current_stage)}: idle {int(idle)} min"
        items.append({
            "id": f"live:{j.id}", "source": "live", "lead_id": None, "journey_id": j.id,
            "business_name": j.business_name or prof.get("business_name") or "(not yet named)", "segment": seg_label,
            "segment_code": SEGMENT_LABEL_TO_CODE.get((seg_label or "").lower()), "city": city, "city_tier": tier,
            "language": lang, "language_code": code, "lead_source": ml.journey_features(j).lead_source,
            "stage": FUNNEL_STAGE_OF.get(j.current_stage), "digital_stage": j.current_stage, "drop_reason": j.stage_detail,
            "drop_point": drop, "category": "Live journey stalled",
            "propensity": score.propensity_score, "stage_adjusted_propensity": round(p_stage, 4), "risk_tier": score.risk_tier,
            "top_risk_factors": _factor_labels(score.top_risk_factors), "top_positive_factors": _factor_labels(score.top_positive_factors),
            "recommended_action": _live_action(j, score), "additional_actions": [],
            "recoverability": rec, "est_monthly_value_inr": value,
            "expected_value_inr": int(round(p_stage * rec * value * 12)),
            "idle_minutes": round(idle, 1), "created_date": _aware(j.created_at).date().isoformat(),
            "contact": {"name": None, "role": None, "phone_masked": mask_phone(j.contact_phone)},
            "_name": None, "_partner_code": j.partner_code,
        })
    return items


# ---------------------------------------------------------------------------
# queue
# ---------------------------------------------------------------------------
def _handled(db: Session) -> tuple[set[str], dict[str, dict]]:
    """(hidden item ids, last action per item)."""
    hidden: set[str] = set()
    last: dict[str, dict] = {}
    now = utcnow()
    for a in db.scalars(select(TriageAction).order_by(TriageAction.ts)):
        last[a.item_id] = {"action": a.action, "note": a.note, "ts": _aware(a.ts).isoformat()}
        if a.action in ("won", "lost"):
            hidden.add(a.item_id)
        elif a.action == "snooze":
            if _aware(a.ts) > now - timedelta(hours=SNOOZE_HOURS):
                hidden.add(a.item_id)
            else:
                hidden.discard(a.item_id)
    return hidden, last


def _public(item: dict, links: dict, last: dict | None) -> dict:
    out = {k: v for k, v in item.items() if not k.startswith("_")}
    out["actions"] = links
    out["last_action"] = last
    return out


def triage_queue(
    db: Session, *, partner_code: str | None = None, segment: str | None = None, city: str | None = None, tier: int | None = None,
    source: str = "all", risk_tier: str | None = None, limit: int = 20, offset: int = 0, idle_minutes: float | None = None,
) -> dict:
    code = (partner_code or "").strip().upper() or None
    partner = db.get(Partner, code) if code else None
    seg_label = norm_segment(segment) if segment else None
    idle = LIVE_IDLE_MINUTES if idle_minutes is None else idle_minutes
    items: list[dict] = []
    if source in ("all", "live"):
        items += _live_items(db, partner, idle)
    if source in ("all", "historical"):
        hist = _historical_items()
        if partner and partner.city:
            hist = [i for i in hist if i["city"].lower() == partner.city.lower()]
        items += hist

    def keep(i: dict) -> bool:
        if seg_label and i["segment"] != seg_label:
            return False
        if city and (i["city"] or "").lower() != city.strip().lower():
            return False
        if tier and i["city_tier"] != int(tier):
            return False
        if risk_tier and i["risk_tier"].lower() != risk_tier.strip().lower():
            return False
        return True

    items = [i for i in items if keep(i)]
    hidden, last = _handled(db)
    items = [i for i in items if i["id"] not in hidden]
    items.sort(key=lambda i: -i["expected_value_inr"])
    total = len(items)
    page = items[max(0, offset): max(0, offset) + max(1, min(limit, 200))]
    out = []
    for i in page:
        links = build_links(item_id=i["id"], name=i.get("_name") or i["contact"].get("name") or i["business_name"], language_code=i["language_code"],
                            partner=partner, partner_code=code or i.get("_partner_code"), journey_id=i["journey_id"], lead_id=i["lead_id"], phone_masked=i["contact"].get("phone_masked"))
        out.append(_public(i, links, last.get(i["id"])))
    return {
        "total": total, "limit": limit, "offset": offset, "partner_code": code, "territory": partner.city if partner else None,
        "live_idle_threshold_minutes": idle,
        "summary": {
            "total_expected_value_inr": sum(i["expected_value_inr"] for i in items),
            "live": sum(1 for i in items if i["source"] == "live"),
            "historical": sum(1 for i in items if i["source"] == "historical"),
            "high_propensity": sum(1 for i in items if i["risk_tier"] == "High Propensity"),
        },
        "items": out,
    }


def find_item(db: Session, item_id: str, partner_code: str | None = None) -> dict | None:
    """Look up one queue item by id (ignoring filters / handled state)."""
    if item_id.startswith("hist:"):
        return next((i for i in _historical_items() if i["id"] == item_id), None)
    if item_id.startswith("live:"):
        j = db.get(Journey, item_id[5:])
        if j is None:
            return None
        found = [i for i in _live_items(db, None, -1) if i["id"] == item_id]  # idle threshold ignored
        return found[0] if found else None
    return None


def record_action(db: Session, item_id: str, action: str, partner_code: str | None, note: str | None) -> dict:
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
    item = find_item(db, item_id)
    if item is None:
        raise LookupError("Triage item not found")
    code = (partner_code or "").strip().upper() or None
    row = TriageAction(item_id=item_id, partner_code=code, action=action, note=(note or None))
    db.add(row)
    db.commit()
    partner = db.get(Partner, code) if code else None
    links = build_links(item_id=item_id, name=item.get("_name") or item["business_name"], language_code=item["language_code"], partner=partner,
                        partner_code=code or item.get("_partner_code"), journey_id=item["journey_id"], lead_id=item["lead_id"], phone_masked=item["contact"].get("phone_masked"))
    return {"item_id": item_id, "action": action, "note": note, "recorded_at": _aware(row.ts).isoformat(), "next": links.get(action) if action in links else None}
