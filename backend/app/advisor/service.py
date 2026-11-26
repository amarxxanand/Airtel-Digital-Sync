"""Advisor service: sessions, persistence, journey tracking. OWNERSHIP: advisor agent.

Used by the advisor router and by the WhatsApp simulator (channel='whatsapp').
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.advisor import nlg
from app.advisor.dialog import Dialog, TurnResult, missing_slots
from app.advisor.llm import get_provider
from app.advisor.models import AdvisorSession
from app.advisor.schemas import AdvisorTurn, ChatMessage
from app.core.events import create_journey, track_event, update_journey
from app.core.ids import new_id
from app.core.privacy import redact_text
from app.partner import service as partner_service
from app.schemas.commerce import Recommendation
from app.schemas.common import BusinessProfile

log = logging.getLogger("app.advisor")


def _provider() -> Any:
    try:
        p = get_provider()
        return None if p.name == "none" else p
    except Exception:  # pragma: no cover - defensive
        return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get(db: Session, session_id: str) -> AdvisorSession:
    s = db.get(AdvisorSession, session_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Advisor session not found")
    return s


def _profile(s: AdvisorSession) -> BusinessProfile:
    try:
        return BusinessProfile.model_validate(s.profile or {})
    except Exception:
        return BusinessProfile()


def _dialog(s: AdvisorSession) -> Dialog:
    return Dialog(state=s.state, profile=_profile(s), meta=dict(s.meta or {}), language=s.language,
                  last_rec=s.last_recommendation, provider=_provider(), partner_code=s.partner_code)


def _log(s: AdvisorSession, role: str, text: str, kind: str = "text") -> None:
    s.transcript = [*(s.transcript or []), {"role": role, "text": redact_text(text or ""), "kind": kind, "ts": _now()}]


def _persist(db: Session, s: AdvisorSession, d: Dialog, r: TurnResult) -> None:
    s.state = r.state
    s.language = d.lang
    d.profile = d.profile.model_copy(update={"preferred_language": d.lang})
    s.profile = d.profile.model_dump(mode="json")
    s.meta = dict(d.meta)
    if d.rec is not None:
        s.last_recommendation = d.rec.model_dump(mode="json")
    for m in r.messages:
        _log(s, "assistant", m.text, m.kind)
    _track(db, s, d, r)
    db.commit()


def _track(db: Session, s: AdvisorSession, d: Dialog, r: TurnResult) -> None:
    j = s.journey_id
    if not j:
        return
    p = d.profile
    try:
        fields: dict[str, Any] = {"profile_json": p.model_dump(mode="json")}
        if p.business_name:
            fields["business_name"] = p.business_name
        if p.city:
            fields["city"] = p.city
        if d.rec is not None:
            fields["segment"] = d.rec.segment
            # what the owner would pay on the recommended plan (list price minus the contract saving)
            fields["monthly_value_inr"] = d.rec.monthly_contract_inr or d.rec.monthly_total_inr
        elif p.segment:
            fields["segment"] = p.segment
        update_journey(db, j, **fields)
        for ev in r.events:
            if ev == "needs_assessed":
                track_event(db, j, "needs_assessed", "advisor_needs_assessed",
                            {"segment": d.rec.segment if d.rec else p.segment, "channel": s.channel})
            elif ev == "recommended" and d.rec is not None:
                track_event(db, j, "recommended", "advisor_recommended", {
                    "products": [ln.product_id for ln in d.rec.lines],
                    "monthly_total_inr": d.rec.monthly_total_inr,
                    "blocked": [b.product_id for b in d.rec.blocked],
                    "language": d.lang, "channel": s.channel,
                })
            elif ev == "expert_requested":
                track_event(db, j, "recommended" if d.rec else "needs_assessed", "expert_requested",
                            {"channel": s.channel}, stage_detail="Customer asked for an expert call")
    except Exception:  # tracking must never break the conversation
        log.exception("journey tracking failed")


def _turn(s: AdvisorSession, r: TurnResult | None = None, *, full_history: bool = False) -> AdvisorTurn:
    profile = _profile(s)
    rec = None
    if r is not None and r.recommendation is not None:
        rec = r.recommendation
    elif s.last_recommendation and s.state in ("RECOMMENDED", "REFINE"):
        rec = Recommendation.model_validate(s.last_recommendation)
    if rec is not None:
        rec = nlg.localize_recommendation(rec, profile, s.language)
    reasons = dict(r.reasons) if r is not None else {}
    if rec is not None and not reasons:
        reasons = {ln.product_id: nlg.reason_for(ln, s.language) for ln in [*rec.lines, *rec.addons]}
    if full_history:
        messages = [ChatMessage(role=m["role"], text=m["text"], kind=m.get("kind", "text"))
                    for m in (s.transcript or [])]
    else:
        messages = list(r.messages) if r else []
    return AdvisorTurn(
        session_id=s.id, journey_id=s.journey_id, language=s.language, state=s.state, messages=messages,
        quick_replies=list(r.quick_replies) if r else [], profile=profile, missing_slots=missing_slots(profile),
        recommendation=rec, reasons_localized=reasons, quote_preview=r.quote_preview if r else None,
        done=bool(r.done) if r else False, llm_used=bool(r.llm_used) if r else False,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def start_session(
    db: Session,
    language: str = "en",
    channel: str = "web",
    partner_code: str | None = None,
    assisted: bool = False,
    prefill_profile: BusinessProfile | dict | None = None,
) -> AdvisorTurn:
    lang = nlg.norm_lang(language)
    partner_code = (partner_code or "").strip() or None
    journey = create_journey(db, channel="assisted" if assisted and channel == "web" else channel,
                             language=lang, partner_code=partner_code)
    if partner_code:
        try:
            partner_service.record_attribution(db, partner_code=partner_code, event="lead", journey_id=journey.id)
        except Exception:
            log.exception("partner attribution failed")
    profile = BusinessProfile(preferred_language=lang)  # type: ignore[arg-type]
    s = AdvisorSession(id=new_id("ADV"), journey_id=journey.id, language=lang, channel=channel, state="GREETING",
                       profile=profile.model_dump(mode="json"), transcript=[], meta={}, partner_code=partner_code,
                       assisted=bool(assisted))
    db.add(s)
    db.flush()
    d = _dialog(s)
    if prefill_profile:
        fields = prefill_profile.model_dump(exclude_unset=True, exclude_none=True) if isinstance(
            prefill_profile, BusinessProfile) else {k: v for k, v in dict(prefill_profile).items() if v is not None}
        fields.pop("preferred_language", None)
        r = d.start() if not fields else _start_with_prefill(d, fields)
    else:
        r = d.start()
    _persist(db, s, d, r)
    return _turn(s, r)


def _start_with_prefill(d: Dialog, fields: dict[str, Any]) -> TurnResult:
    from app.advisor.dialog import apply_slots

    d.profile = apply_slots(d.profile, fields, replace_needs=True)
    return d.start()


def handle_message(db: Session, session_id: str, text: str | None = None,
                   quick_reply_id: str | None = None) -> AdvisorTurn:
    s = _get(db, session_id)
    if text:
        _log(s, "user", text, "text")
    elif quick_reply_id:
        _log(s, "user", f"[{quick_reply_id}]", "text")
    d = _dialog(s)
    try:
        r = d.handle(text=text, quick_reply_id=quick_reply_id)
    except Exception:
        log.exception("advisor turn failed")
        r = TurnResult(state=s.state, messages=[ChatMessage(role="assistant", text=nlg.t(s.language, "error"),
                                                            kind="error")])
    _persist(db, s, d, r)
    return _turn(s, r)


def update_profile(db: Session, session_id: str, fields: dict[str, Any], recommend_now: bool = False) -> AdvisorTurn:
    s = _get(db, session_id)
    d = _dialog(s)
    if "preferred_language" in fields:
        d.lang = nlg.norm_lang(fields.pop("preferred_language"))
    r = d.apply_profile(fields, recommend_now=recommend_now)
    _persist(db, s, d, r)
    return _turn(s, r)


def get_turn(db: Session, session_id: str) -> AdvisorTurn:
    return _turn(_get(db, session_id), full_history=True)


def get_session(db: Session, session_id: str) -> AdvisorSession | None:
    return db.get(AdvisorSession, session_id)


def explain(product_id: str, language: str) -> tuple[str, bool]:
    """Plain-language 'what is X?' (template; LLM only to translate when no localized template)."""
    from app.core.data import products

    lang = nlg.norm_lang(language)
    pid = product_id.upper().strip()
    if pid not in products():
        raise HTTPException(status_code=404, detail="Unknown product")
    text = nlg.explain_text(pid, lang)
    if lang != "en" and not nlg.has(lang, f"explain.{pid}"):
        prov = _provider()
        if prov is not None:
            base = nlg.explain_text(pid, "en")
            out, used = nlg.polish(base, lang, allowed_amounts=set(), allowed_products={pid}, provider=prov)
            if used:
                return out, True
    return text, False


# --- advisor NLU benchmark (scripts/eval_advisor_nlu.py) ------------------------------------
BENCHMARK_SOURCES = (("var", "ml/advisor_eval.json"), ("data", "ground_truth/advisor_eval.json"))


def benchmark(detail: str = "summary") -> dict[str, Any]:
    """The latest advisor NLU benchmark report: var/ml/advisor_eval.json (a local run), else the committed snapshot
    data/ground_truth/advisor_eval.json. detail=summary drops the per-case rows; detail=cases keeps them.
    Always carries ``active`` (the configured provider's status) and never raises."""
    import json

    from app.advisor.llm import provider_status
    from app.core.config import get_settings

    try:
        active = provider_status()
    except Exception as exc:  # pragma: no cover - provider_status never raises; belt and braces
        active = {"available": False, "last_error": type(exc).__name__}
    try:
        s = get_settings()
        roots = {"var": s.var_dir, "data": s.data_dir}
        errors: list[str] = []
        for root, rel in BENCHMARK_SOURCES:
            path = roots[root] / rel
            if not path.is_file():
                continue
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                errors.append(f"{root}/{rel}: {type(exc).__name__}")
                continue
            if not isinstance(report, dict):
                errors.append(f"{root}/{rel}: not an object")
                continue
            if detail != "cases":
                report.pop("cases", None)
            report.update({"available": True, "source": f"{root}/{rel}", "detail": "cases" if detail == "cases"
                           else "summary", "active": active})
            return report
        out: dict[str, Any] = {"available": False, "active": active}
        if errors:
            out["error"] = "; ".join(errors)
        return out
    except Exception as exc:  # never fail the judge console
        log.warning("advisor benchmark unavailable: %s", type(exc).__name__)
        return {"available": False, "active": active, "error": type(exc).__name__}
