"""Platform routes: health, metadata, journey lookup. OWNERSHIP: platform."""

from __future__ import annotations

import importlib
import shutil

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.events import FUNNEL_STAGE_OF, STAGES, get_journey, journey_events
from app.core.privacy import mask_phone
from app.schemas.common import LANGUAGES, SEGMENT_LABELS

router = APIRouter(prefix="/api/v1", tags=["system"])


def _optional_status(module: str, fn: str) -> object:
    """Ask a module for its status if it exposes one (never fails health)."""
    try:
        mod = importlib.import_module(module)
        f = getattr(mod, fn, None)
        return f() if callable(f) else None
    except Exception as exc:  # pragma: no cover - defensive
        return {"error": type(exc).__name__}


@router.get("/health")
def health() -> dict:
    s = get_settings()
    tesseract = shutil.which(s.tesseract_cmd or "tesseract") is not None
    return {
        "status": "ok",
        "version": s.app_version,
        "env": s.env,
        "reference_date": s.reference_date.isoformat(),
        "llm_provider": s.llm_provider,
        "llm": _optional_status("app.advisor.llm", "provider_status"),
        "ocr_engine": "tesseract" if tesseract else "unavailable",
        "ml": _optional_status("app.ml.service", "model_status"),
    }


@router.get("/meta")
def meta() -> dict:
    s = get_settings()
    return {
        "languages": [{"code": k, **v} for k, v in LANGUAGES.items()],
        "segments": [{"code": k, "label": v} for k, v in SEGMENT_LABELS.items()],
        "reference_date": s.reference_date.isoformat(),
        "journey_stages": list(STAGES),
        "consent_notice_version": s.consent_notice_version,
    }


@router.get("/journeys/{journey_id}")
def journey(journey_id: str, db: Session = Depends(get_db)) -> dict:
    j = get_journey(db, journey_id)
    if j is None:
        raise HTTPException(status_code=404, detail="Journey not found")
    return {
        "journey_id": j.id,
        "channel": j.channel,
        "language": j.language,
        "partner_code": j.partner_code,
        "business_name": j.business_name,
        "segment": j.segment,
        "city": j.city,
        "current_stage": j.current_stage,
        "funnel_stage": FUNNEL_STAGE_OF.get(j.current_stage),
        "stage_detail": j.stage_detail,
        "status": j.status,
        "quote_id": j.quote_id,
        "kyc_application_id": j.kyc_application_id,
        "order_id": j.order_id,
        "contact_phone_masked": mask_phone(j.contact_phone),
        "created_at": j.created_at,
        "last_event_at": j.last_event_at,
        "events": [
            {"ts": e.ts, "stage": e.stage, "event": e.event, "actor": e.actor, "detail": e.detail}
            for e in journey_events(db, j.id)
        ],
    }
