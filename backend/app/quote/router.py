"""HTTP routes for the quote module. OWNERSHIP: commerce agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.quote import service
from app.quote.pdf import render_quote_pdf
from app.schemas.commerce import QuoteCreateIn, QuoteOut, QuotePatchIn, QuotePreviewIn

router = APIRouter(prefix="/api/v1/quotes", tags=["quote"])


def _404(quote_id: str) -> HTTPException:
    return HTTPException(404, f"Quote {quote_id} not found.")


@router.post("/preview", response_model=QuoteOut)
def preview(body: QuotePreviewIn) -> QuoteOut:
    return service.price_cart(body.profile, body.lines, body.contract_months, body.partner_code,
                              language=body.language)


@router.post("", response_model=QuoteOut, status_code=201)
def create(body: QuoteCreateIn, db: Session = Depends(get_db)) -> QuoteOut:
    return service.create_quote(db, journey_id=body.journey_id, profile=body.profile, lines=body.lines,
                                contract_months=body.contract_months, partner_code=body.partner_code,
                                language=body.language)


@router.get("/shared/{share_token}", response_model=QuoteOut)
def shared(share_token: str, lang: str | None = Query(default=None, max_length=8),
           db: Session = Depends(get_db)) -> QuoteOut:
    q = service.get_quote_by_token(db, share_token, lang)
    if q is None:
        raise HTTPException(404, "This quote link is invalid or has been removed.")
    return q


@router.get("/{quote_id}", response_model=QuoteOut)
def get(quote_id: str, lang: str | None = Query(default=None, max_length=8),
        db: Session = Depends(get_db)) -> QuoteOut:
    q = service.get_quote(db, quote_id, lang)
    if q is None:
        raise _404(quote_id)
    return q


@router.patch("/{quote_id}", response_model=QuoteOut)
def patch(quote_id: str, body: QuotePatchIn, db: Session = Depends(get_db)) -> QuoteOut:
    try:
        return service.update_quote(db, quote_id, lines=body.lines, contract_months=body.contract_months,
                                    profile=body.profile, language=body.language)
    except service.QuoteNotFound:
        raise _404(quote_id) from None
    except service.QuoteStateError as e:
        raise HTTPException(409, str(e)) from None


@router.post("/{quote_id}/accept", response_model=QuoteOut)
def accept(quote_id: str, lang: str | None = Query(default=None, max_length=8),
           db: Session = Depends(get_db)) -> QuoteOut:
    try:
        return service.accept_quote(db, quote_id, lang)
    except service.QuoteNotFound:
        raise _404(quote_id) from None
    except service.QuoteStateError as e:
        raise HTTPException(409, str(e)) from None


@router.get("/{quote_id}/pdf")
def pdf(quote_id: str, lang: str | None = Query(default=None, max_length=8),
        db: Session = Depends(get_db)) -> Response:
    """Quote PDF in ``lang`` (any of the 10 UI languages; unknown or missing -> English)."""
    q = service.get_quote(db, quote_id, lang)
    if q is None:
        raise _404(quote_id)
    return Response(render_quote_pdf(q, lang), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{q.quote_id}.pdf"'})
