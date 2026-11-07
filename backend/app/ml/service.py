"""Lead propensity scoring service.

OWNERSHIP: ml-partner agent. CONTRACT (used by partner + advisor):
``score_lead(LeadFeatures) -> LeadScore``. Lazy-loads the joblib artifact,
trains in-process if it is missing, thread-safe.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

import joblib
import numpy as np

from app.core.data import leads_df
from app.ml.features import (
    BINARY, CATEGORICAL, FEATURES, frame_from_features, frame_from_leads, norm_language, row_features,
)
from app.ml.train import MODEL_FAMILY, artifact_path, assign_tier, card_path, train
from app.schemas.leads import Factor, LeadFeatures, LeadScore, LeadScoreOut

log = logging.getLogger("app.ml")

_lock = threading.RLock()
_artifact: dict | None = None

MIN_IMPACT = 0.04  # log-odds below which a factor is not worth reporting
BASE_RATE = 0.0736


# --------------------------------------------------------------------------
# artifact lifecycle
# --------------------------------------------------------------------------
def get_artifact() -> dict:
    global _artifact
    if _artifact is not None:
        return _artifact
    with _lock:
        if _artifact is None:
            path = artifact_path()
            loaded = None
            if path.exists():
                try:
                    loaded = joblib.load(path)
                except Exception:  # corrupt / incompatible sklearn: retrain
                    log.exception("propensity artifact unreadable; retraining")
            if loaded is None:
                train(save=True)
                loaded = joblib.load(path)
            _artifact = loaded
    return _artifact


def reset_cache() -> None:
    global _artifact
    with _lock:
        _artifact = None


def model_card() -> dict:
    get_artifact()
    return json.loads(card_path().read_text(encoding="utf-8"))


def model_status() -> dict:
    """Cheap status for /health (never trains)."""
    try:
        if _artifact is not None:
            return {"loaded": True, "version": _artifact["version"], "trained_at": _artifact["trained_at"], "model": "LogisticRegression (7 features)"}
        if card_path().exists():
            c = json.loads(card_path().read_text(encoding="utf-8"))
            return {"loaded": False, "available": True, "version": c.get("model_version"), "trained_at": c.get("trained_at"),
                    "roc_auc": c.get("metrics", {}).get("roc_auc_mean")}
        return {"loaded": False, "available": False, "note": "will train on first use"}
    except Exception as exc:  # pragma: no cover - defensive
        return {"loaded": False, "error": type(exc).__name__}


# --------------------------------------------------------------------------
# scoring + explanations
# --------------------------------------------------------------------------
def _transform(art: dict, X) -> np.ndarray:
    """Transform and neutralise missing inputs (replace the feature's columns
    with the training mean so its contribution is exactly zero)."""
    pre = art["pipeline"].named_steps["pre"]
    import pandas as pd

    filled = X.copy()
    missing = X.isna()
    # Placeholders so the encoders accept the frame; overwritten below.
    for c in CATEGORICAL:
        filled[c] = filled[c].where(~missing[c], "__missing__")
    for c in BINARY:
        filled[c] = filled[c].where(~missing[c], 0.0)
    Xt = pre.transform(filled)
    for f, cols in art["groups"].items():
        rows = missing[f].to_numpy()
        if rows.any():
            for j in cols:
                Xt[rows, j] = art["col_means"][j]
    return Xt


def _contributions(art: dict, Xt: np.ndarray) -> np.ndarray:
    """(n_rows, n_features) log-odds contribution = coef x (x - training mean), grouped per feature."""
    delta = (Xt - art["col_means"]) * art["coef"]
    return np.column_stack([delta[:, art["groups"][f]].sum(axis=1) if art["groups"][f] else np.zeros(len(Xt)) for f in FEATURES])


def _fmt_or(v: float) -> str:
    return f"x{v:.1f}" if v >= 1 else f"x{v:.2f}"


def _label(feature: str, value: Any, art: dict, lang: str | None) -> str:
    orr = art["odds_ratios"]
    if feature == "has_gstin":
        r = orr["has_gstin"]
        return f"GSTIN on file ({_fmt_or(r)} higher odds)" if value == 1 else f"No GSTIN ({_fmt_or(r)} lower odds)"
    if feature == "has_udyam":
        r = orr["has_udyam"]
        return f"Udyam registered ({_fmt_or(r)} odds)" if value == 1 else f"No Udyam registration ({_fmt_or(r)} lower odds)"
    if feature == "city_tier2":
        r = orr["city_tier2"]
        return f"Tier-2 city ({_fmt_or(r)} odds)" if value == 1 else f"Tier-1 city ({_fmt_or(1 / r)} higher odds than Tier-2)"
    if feature == "regional_language":
        r = orr["regional_language"]
        if value == 1:
            return f"Regional-language owner{f' ({lang})' if lang else ''} ({_fmt_or(r)} odds)"
        return f"English/Hindi-speaking owner ({_fmt_or(1 / r)} higher odds than regional-language)"
    if feature == "existing_accel":
        r = orr["existing_accel"]
        return f"Existing Accel customer ({_fmt_or(r)} higher odds)" if value == 1 else f"Not yet an Accel customer ({_fmt_or(r)} lower odds than existing)"
    if feature == "lead_source":
        return f"{value} lead"
    if feature == "segment":
        return f"{value} segment"
    return feature


def _factors(art: dict, row: dict, contrib: np.ndarray, lang: str | None) -> tuple[list[Factor], list[Factor]]:
    risks, pos = [], []
    for f, c in zip(FEATURES, contrib):
        if abs(c) < MIN_IMPACT:
            continue
        fac = Factor(feature=f, label=_label(f, row[f], art, lang), impact=round(float(c), 3))
        (risks if c < 0 else pos).append(fac)
    risks.sort(key=lambda x: x.impact)
    pos.sort(key=lambda x: -x.impact)
    return risks[:3], pos[:3]


# --------------------------------------------------------------------------
# recommended action
# --------------------------------------------------------------------------
PRICE_DROPS = {"price too high", "competitor offered cheaper plan"}
UNREACHABLE_DROPS = {"unreachable after 3 attempts", "wrong or invalid number", "owner had no time for a visit", "visit not scheduled by sales"}


def recommend_action(
    *, tier: str, risk_features: list[str], stage: str | None = None, drop_reason: str | None = None,
    stage_detail: str | None = None, language: str | None = None, segment: str | None = None, stats: dict | None = None,
) -> str:
    """Rule-based next best action over top risk factors + stage / drop context."""
    st = stats or {}
    g = round(st.get("activation_rate_gstin", 0.096) * 100, 1)
    ng = round(st.get("activation_rate_no_gstin", 0.020) * 100, 1)
    dr = (drop_reason or "").strip().lower()
    detail = (stage_detail or "").lower()
    if dr in PRICE_DROPS or "price" in detail or "too expensive" in detail:
        return "Offer the 24-month plan (lowest catalogue price) or the AirFiber alternative with a transparent quote"
    if dr in UNREACHABLE_DROPS or "unreachable" in detail or "idle" in detail:
        return "WhatsApp nudge with resume link; no visit or call needed"
    if dr in {"quote too complex to understand", "quote took too long to arrive"}:
        return "Send an instant, itemised digital quote in the owner's language via WhatsApp"
    if dr in {"missing gst or udyam document", "document details did not match", "found paperwork too long"} or stage == "Quote accepted" and "kyc" in detail:
        return "Resume Smart KYC on the phone: guided document upload with instant checks, or assist via a channel partner"
    if "has_gstin" in risk_features:
        return f"Send a channel partner for assisted GST + Udyam registration (activation {g}% vs {ng}%)"
    if "regional_language" in risk_features:
        return f"Hand over to the advisor in {language or 'the owner’s language'} or a partner who speaks it"
    if "lead_source" in risk_features and tier != "High Propensity":
        return "Move to a referral or partner-assisted journey; digital-only campaign leads convert poorly"
    if tier == "High Propensity":
        return "Prioritise: personal call within 24 hours and send the digital quote link"
    if segment and "micro" in str(segment).lower() or tier == "High Risk":
        return "Self-serve nurture: automated WhatsApp journey, no field visit"
    return "Follow up via the advisor link; escalate to a partner if no response in 3 days"


def _score_frame(X, feats: list[LeadFeatures]) -> list[LeadScoreOut]:
    art = get_artifact()
    Xt = _transform(art, X)
    probs = art["pipeline"].named_steps["clf"].predict_proba(Xt)[:, 1]
    contribs = _contributions(art, Xt)
    out: list[LeadScoreOut] = []
    for i, f in enumerate(feats):
        row = X.iloc[i].to_dict()
        lang = norm_language(f.preferred_language)
        p = float(probs[i])
        tier = assign_tier(p)
        risks, pos = _factors(art, row, contribs[i], lang)
        action = recommend_action(
            tier=tier, risk_features=[r.feature for r in risks], stage=f.stage_reached, drop_reason=f.drop_reason,
            stage_detail=f.stage_detail, language=lang, segment=row["segment"], stats=art["stats"],
        )
        out.append(
            LeadScoreOut(
                propensity_score=round(p, 4), risk_tier=tier, top_risk_factors=risks, top_positive_factors=pos,
                recommended_action=action, model_version=art["version"], expected_vs_base=round(p / BASE_RATE, 2),
                missing_features=[k for k in FEATURES if row[k] is None or row[k] != row[k]],
            )
        )
    return out


def score_lead(features: LeadFeatures) -> LeadScore:
    """Probability of activation + risk tier + explanations + next best action."""
    return score_leads([features])[0]


def score_leads(items: list[LeadFeatures]) -> list[LeadScoreOut]:
    if not items:
        return []
    return _score_frame(frame_from_features(items), items)


# --------------------------------------------------------------------------
# historical leads + journeys
# --------------------------------------------------------------------------
def features_from_lead_row(r: dict) -> LeadFeatures:
    def c(k):
        v = r.get(k)
        return None if v is None or (isinstance(v, float) and v != v) else v

    def yn(v):
        return None if v is None else str(v).strip().upper() == "Y"

    prov = c("current_provider")
    return LeadFeatures(
        lead_source=c("lead_source"), city_tier=int(c("city_tier")) if c("city_tier") is not None else None,
        segment=c("segment"), business_type=c("business_type"),
        employee_count=int(c("employee_count")) if c("employee_count") is not None else None,
        num_sites=int(c("num_sites")) if c("num_sites") is not None else None,
        annual_turnover_band=c("annual_turnover_band"), has_gstin=yn(c("has_gstin")), has_udyam=yn(c("has_udyam")),
        current_internet=c("current_internet"),
        current_provider=prov if isinstance(prov, str) else "None",  # pandas reads the value "None" as NaN
        monthly_telecom_spend_inr=c("monthly_telecom_spend_inr"), preferred_language=c("preferred_language"),
        contact_role=c("contact_role"), state=c("state"), city=c("city"),
        products_of_interest=[p for p in str(c("products_of_interest") or "").split(";") if p],
        stage_reached=c("stage_reached"), drop_reason=c("drop_reason"),
    )


def score_historical(lead_ids: list[str] | None = None) -> dict[str, LeadScoreOut]:
    """Score historical leads (all if lead_ids is None) with the production model."""
    df = leads_df()
    if lead_ids is not None:
        df = df[df["lead_id"].isin(lead_ids)]
    recs = df.to_dict(orient="records")
    feats = [features_from_lead_row(r) for r in recs]
    X = frame_from_leads(df)
    scores = _score_frame(X, feats)
    for r, s in zip(recs, scores):
        s.lead_id = r["lead_id"]
    return {s.lead_id: s for s in scores}


_hist_cache: dict[str, LeadScoreOut] | None = None
_hist_version: str | None = None


def historical_scores() -> dict[str, LeadScoreOut]:
    """All 5000 historical scores, cached per model version."""
    global _hist_cache, _hist_version
    art = get_artifact()
    with _lock:
        if _hist_cache is None or _hist_version != art["version"]:
            _hist_cache = score_historical()
            _hist_version = art["version"]
        return _hist_cache


CHANNEL_SOURCE = {"web": "Website form", "whatsapp": "WhatsApp campaign", "voice": "Inbound call",
                  "assisted": "Channel partner", "partner": "Channel partner"}


def journey_features(journey) -> LeadFeatures:
    from app.core.events import FUNNEL_STAGE_OF

    prof = dict(journey.profile_json or {})
    source = CHANNEL_SOURCE.get(journey.channel or "web", "Website form")
    if journey.partner_code and source == "Website form":
        source = "Channel partner"
    segment = prof.get("segment") or journey.segment
    return LeadFeatures(
        lead_source=source, city_tier=prof.get("city_tier"), segment=segment, business_type=prof.get("business_type"),
        employee_count=prof.get("employee_count"), num_sites=prof.get("num_sites"), has_gstin=prof.get("has_gstin"),
        has_udyam=prof.get("has_udyam"), current_internet=prof.get("current_internet"),
        preferred_language=prof.get("preferred_language") or journey.language, state=prof.get("state"),
        city=prof.get("city") or journey.city, stage_reached=FUNNEL_STAGE_OF.get(journey.current_stage),
        stage_detail=journey.stage_detail,
    )


def score_journey(journey) -> LeadScoreOut:
    """Score a live digital journey from its profile_json + channel."""
    return score_leads([journey_features(journey)])[0]
