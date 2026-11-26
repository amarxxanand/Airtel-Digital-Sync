"""HTTP routes for the advisor module. OWNERSHIP: advisor agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.advisor import service
from app.advisor.schemas import AdvisorTurn, ExplainIn, ExplainOut, MessageIn, ProfilePatchIn, SessionCreateIn
from app.core.db import get_db
from app.schemas.common import LANGUAGES

router = APIRouter(prefix="/api/v1/advisor", tags=["advisor"])


@router.get("/languages")
def languages() -> list[dict]:
    return [{"code": k, **v} for k, v in LANGUAGES.items()]


@router.get("/benchmark")
def benchmark(detail: str = "summary") -> dict:
    """Advisor NLU benchmark (slot extraction per provider and language); detail=summary|cases. Never fails."""
    try:
        return service.benchmark(detail)
    except Exception as exc:  # pragma: no cover - service.benchmark never raises
        return {"available": False, "error": type(exc).__name__}


@router.post("/sessions", response_model=AdvisorTurn)
def create_session(body: SessionCreateIn, db: Session = Depends(get_db)) -> AdvisorTurn:
    return service.start_session(db, language=body.language, channel=body.channel, partner_code=body.partner_code,
                                 assisted=body.assisted, prefill_profile=body.prefill_profile)


@router.post("/sessions/{session_id}/messages", response_model=AdvisorTurn)
def post_message(session_id: str, body: MessageIn, db: Session = Depends(get_db)) -> AdvisorTurn:
    if not (body.text and body.text.strip()) and not body.quick_reply_id:
        raise HTTPException(status_code=422, detail="Send either text or quick_reply_id")
    return service.handle_message(db, session_id, text=body.text, quick_reply_id=body.quick_reply_id)


@router.patch("/sessions/{session_id}/profile", response_model=AdvisorTurn)
def patch_profile(session_id: str, body: ProfilePatchIn, db: Session = Depends(get_db)) -> AdvisorTurn:
    fields = body.model_dump(exclude_unset=True)
    recommend_now = bool(fields.pop("recommend_now", False))
    return service.update_profile(db, session_id, fields, recommend_now=recommend_now)


@router.get("/sessions/{session_id}", response_model=AdvisorTurn)
def get_session(session_id: str, db: Session = Depends(get_db)) -> AdvisorTurn:
    return service.get_turn(db, session_id)


@router.post("/explain", response_model=ExplainOut)
def explain(body: ExplainIn) -> ExplainOut:
    text, used = service.explain(body.product_id, body.language)
    return ExplainOut(product_id=body.product_id.upper(), language=body.language, text=text, llm_used=used)
