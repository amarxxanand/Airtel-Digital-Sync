"""Feature mapping shared by training and inference (7 production features).

Categorical: lead_source, segment (one-hot).  Binary: has_gstin, has_udyam,
city_tier2, regional_language, existing_accel.  Missing inputs stay NaN/None
so the scorer can neutralise them (contribution 0) instead of guessing.
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

from app.schemas.common import LANGUAGES, SEGMENT_LABELS, SEGMENT_LABEL_TO_CODE
from app.schemas.leads import LeadFeatures

CATEGORICAL = ["lead_source", "segment"]
BINARY = ["has_gstin", "has_udyam", "city_tier2", "regional_language", "existing_accel"]
FEATURES = CATEGORICAL + BINARY

LEAD_SOURCES = ["Field sales", "Website form", "Channel partner", "Inbound call", "Referral", "WhatsApp campaign"]
_SOURCE_LOWER = {s.lower(): s for s in LEAD_SOURCES}
_SOURCE_ALIAS = {
    "web": "Website form", "website": "Website form", "whatsapp": "WhatsApp campaign",
    "partner": "Channel partner", "assisted": "Channel partner", "field": "Field sales",
    "call": "Inbound call", "referral lead": "Referral",
}
_CODE_TO_NAME = {code: v["name"] for code, v in LANGUAGES.items()}
ENGLISH_HINDI = {"english", "hindi"}
ACCEL_PROVIDERS = {"accel", "accel (mobile only)"}


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and not v.strip())


def norm_source(v: Any) -> str | None:
    if _blank(v):
        return None
    s = str(v).strip().lower()
    return _SOURCE_LOWER.get(s) or _SOURCE_ALIAS.get(s)


def norm_segment(v: Any) -> str | None:
    """Accept code ('micro') or dataset label; return the dataset label."""
    if _blank(v):
        return None
    s = str(v).strip().lower()
    if s in SEGMENT_LABELS:
        return SEGMENT_LABELS[s]
    if s in SEGMENT_LABEL_TO_CODE:
        return SEGMENT_LABELS[SEGMENT_LABEL_TO_CODE[s]]
    return None


def norm_language(v: Any) -> str | None:
    """Return the language NAME ('Hindi') from a code or name; None if unknown/missing."""
    if _blank(v):
        return None
    s = str(v).strip()
    if s.lower() in _CODE_TO_NAME:
        return _CODE_TO_NAME[s.lower()]
    return s.title()


def _yn(v: Any) -> float:
    if _blank(v):
        return math.nan
    if isinstance(v, str):
        t = v.strip().lower()
        if t in {"y", "yes", "true", "1"}:
            return 1.0
        if t in {"n", "no", "false", "0"}:
            return 0.0
        return math.nan
    return 1.0 if bool(v) else 0.0


def row_features(r: dict[str, Any]) -> dict[str, Any]:
    """Map one raw record (smb_leads row or LeadFeatures dict) to the 7 features."""
    tier = r.get("city_tier")
    lang = norm_language(r.get("preferred_language"))
    prov = r.get("current_provider")
    return {
        "lead_source": norm_source(r.get("lead_source")),
        "segment": norm_segment(r.get("segment")),
        "has_gstin": _yn(r.get("has_gstin")),
        "has_udyam": _yn(r.get("has_udyam")),
        "city_tier2": math.nan if _blank(tier) else float(int(tier) == 2),
        "regional_language": math.nan if lang is None else float(lang.lower() not in ENGLISH_HINDI),
        "existing_accel": math.nan if _blank(prov) else float(str(prov).strip().lower() in ACCEL_PROVIDERS),
    }


def frame_from_leads(df: pd.DataFrame) -> pd.DataFrame:
    """Historical rows. pandas reads the provider value "None" as NaN, so for
    the dataset a blank provider means "no current provider" => not Accel."""
    out = pd.DataFrame([row_features(r) for r in df.to_dict(orient="records")], columns=FEATURES)
    out["existing_accel"] = out["existing_accel"].fillna(0.0)
    return out


def frame_from_features(items: list[LeadFeatures]) -> pd.DataFrame:
    return pd.DataFrame([row_features(f.model_dump()) for f in items], columns=FEATURES)
