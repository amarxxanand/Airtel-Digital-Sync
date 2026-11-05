"""HTTP routes for the catalogue module. OWNERSHIP: commerce agent."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.catalogue import service
from app.catalogue.eligibility import has_errors, rule_summary
from app.core.data import get_product, products
from app.schemas.commerce import (
    CityOut,
    ClassifyIn,
    ClassifyOut,
    EligibilityIn,
    EligibilityOut,
    ProductOut,
    Recommendation,
    RecommendIn,
)
from app.schemas.common import SEGMENT_LABELS, Product

router = APIRouter(prefix="/api/v1/catalogue", tags=["catalogue"])


def _out(p: Product, lang: str | None = None) -> ProductOut:
    out = ProductOut(**p.model_dump(), rules=rule_summary(p))
    if lang:  # customer-facing description in the shopper's language (English fallback)
        from app.advisor.i18n_lookup import localized_reason

        out.description = localized_reason(None, p.product_id, lang, out.description) or out.description
    return out


@router.get("/products", response_model=list[ProductOut])
def list_products(lang: str | None = None) -> list[ProductOut]:
    return [_out(p, lang) for p in products().values()]


@router.get("/products/{product_id}", response_model=ProductOut)
def product(product_id: str) -> ProductOut:
    p = get_product(product_id)
    if p is None:
        raise HTTPException(404, f"Product {product_id} not found.")
    return _out(p)


@router.get("/cities", response_model=list[CityOut])
def cities() -> list[CityOut]:
    return [CityOut(**c) for c in service.list_cities()]


@router.post("/classify", response_model=ClassifyOut)
def classify(body: ClassifyIn) -> ClassifyOut:
    d = service.classify_detail(body.business_type)
    return ClassifyOut(segment=d["segment"], segment_label=SEGMENT_LABELS[d["segment"]],
                       confidence=d["confidence"], business_type=d["business_type"])


@router.post("/eligibility", response_model=EligibilityOut)
def eligibility(body: EligibilityIn) -> EligibilityOut:
    issues = service.check_eligibility(body.profile, body.cart)
    return EligibilityOut(valid=not has_errors(issues), issues=issues)


@router.post("/recommend", response_model=Recommendation)
def recommend(body: RecommendIn) -> Recommendation:
    return service.recommend(body.profile)
