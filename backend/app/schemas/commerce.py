"""Recommendation + quote contracts.

OWNERSHIP: commerce module (app/catalogue, app/quote). Additive changes only:
other modules (advisor, orders, whatsapp, frontend) depend on these fields.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import BusinessProfile, CartLine, EligibilityIssue, SegmentCode


class RecommendedLine(BaseModel):
    product_id: str
    product_name: str
    category: str
    unit: str
    quantity: int
    unit_price_inr: int
    monthly_inr: int  # unit_price_inr * quantity
    one_time_inr: int  # setup fee * quantity
    min_contract_months: int
    install_days: int
    reason: str  # plain-language, jargon-free English rationale
    reason_key: str | None = None  # i18n key for the rationale template
    optional: bool = False  # True = suggested add-on, not pre-selected
    locked_reason: str | None = None  # why it can't be removed (others depend on it)


class Feasibility(BaseModel):
    """Fibre coverage at the owner's pincode, checked before the quote (app/catalogue/feasibility.py)."""
    pincode: str
    fibre_available: bool
    fibre_install_days: int | None = None
    airfiber_install_days: int
    source: Literal["mock_coverage_map"] = "mock_coverage_map"


class SpendComparison(BaseModel):
    """What the owner pays today vs this bundle on the recommended plan, both per month with GST."""
    current_monthly_inr: int
    bundle_monthly_inr: int  # recommended plan incl. GST (= the quote's monthly total for the same cart)
    delta_inr: int  # bundle - current; negative = the owner saves
    per_day_inr: int  # |delta| / 30
    yearly_inr: int  # |delta| x 12
    services: int  # products in the bundle (one bill)


class Recommendation(BaseModel):
    segment: SegmentCode
    segment_label: str
    lines: list[RecommendedLine]  # core bundle (pre-selected)
    addons: list[RecommendedLine] = Field(default_factory=list)  # optional extras
    blocked: list[EligibilityIssue] = Field(default_factory=list)  # wanted but ineligible
    monthly_total_inr: int  # core lines at list price, before contract discount/GST
    one_time_total_inr: int
    contract_months: int
    monthly_contract_inr: int | None = None  # core lines on the recommended plan, before GST (= quote after discount)
    feasibility: Feasibility | None = None  # fibre coverage at profile.pincode (None until a pincode is known)
    spend: SpendComparison | None = None  # vs profile.current_monthly_spend_inr (None if unknown)
    within_budget: bool | None = None
    budget_note: str | None = None
    peer_insight: str | None = None  # "68% of clinics like yours chose ..."
    summary: str  # 1-2 sentence plain-English summary
    # --- additive (commerce) ---
    assumptions: list[str] = Field(default_factory=list)  # defaults the engine assumed
    business_type_canonical: str | None = None  # dataset business type, if recognised
    nudges: list[str] = Field(default_factory=list)  # e.g. assisted GST/Udyam registration


class QuoteLineOut(BaseModel):
    product_id: str
    product_name: str
    category: str
    unit: str
    quantity: int
    unit_price_inr: int
    monthly_inr: int
    one_time_inr: int
    min_contract_months: int
    install_days: int
    optional: bool = False
    reason: str | None = None  # localized when a language is requested (English fallback)
    reason_key: str | None = None  # i18n key of the rationale (additive)


QuoteStatus = Literal["draft", "accepted", "ordered", "expired"]


class TermOption(BaseModel):
    """Price of the same cart on another contract length (for the contract picker)."""
    months: int
    monthly_after_discount_inr: int  # before GST
    discount_pct: float  # saving vs list price, 0.08 = 8%


class QuoteOut(BaseModel):
    quote_id: str
    journey_id: str | None = None
    share_token: str
    status: QuoteStatus
    profile: BusinessProfile
    lines: list[QuoteLineOut]
    contract_months: int
    min_contract_months_required: int
    monthly_subtotal_inr: int  # list prices (middle of each catalogue band) x qty
    discount_pct: float  # contract saving vs list price, e.g. 0.05 for 5%; depends on the cart
    discount_inr: int
    monthly_after_discount_inr: int
    gst_rate: float = 0.18
    monthly_gst_inr: int
    monthly_total_inr: int  # recurring, incl. GST
    one_time_subtotal_inr: int
    one_time_gst_inr: int
    one_time_total_inr: int  # incl. GST
    first_bill_inr: int  # first month + one-time, incl. GST
    total_contract_value_inr: int
    install_eta_days: int  # max install_days across lines
    issues: list[EligibilityIssue] = Field(default_factory=list)
    valid: bool
    partner_code: str | None = None
    created_at: datetime
    valid_until: date
    # --- additive (commerce) ---
    quote_date: date | None = None  # business date the quote was issued
    share_url: str | None = None  # {public_base_url}/q/?t=<share_token>
    discount_note: str | None = None
    term_options: list[TermOption] = Field(default_factory=list)  # allowed contract lengths for this cart


# --- catalogue API (additive) ----------------------------------------------
class ProductOut(BaseModel):
    product_id: str
    category: str
    product_name: str
    description: str
    unit: str
    price_min_inr: int
    price_max_inr: int
    setup_fee_inr: int
    min_contract_months: int
    city_tiers: list[int]
    min_employees: int
    min_sites: int
    requires_gstin: bool
    requires_one_of: list[str] = Field(default_factory=list)
    install_days: int
    target_segments: list[str] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)  # plain-language eligibility rules


class CityOut(BaseModel):
    city: str
    tier: int
    state: str
    in_dataset: bool = True


class ClassifyIn(BaseModel):
    business_type: str


class ClassifyOut(BaseModel):
    segment: SegmentCode
    segment_label: str
    confidence: float
    business_type: str | None = None  # canonical dataset type, if recognised


class EligibilityIn(BaseModel):
    profile: BusinessProfile
    cart: list[CartLine] = Field(default_factory=list)


class EligibilityOut(BaseModel):
    valid: bool
    issues: list[EligibilityIssue] = Field(default_factory=list)


class RecommendIn(BaseModel):
    profile: BusinessProfile


class QuotePreviewIn(BaseModel):
    profile: BusinessProfile = Field(default_factory=BusinessProfile)
    lines: list[CartLine] = Field(default_factory=list)
    contract_months: int | None = Field(default=None, ge=1, le=60)
    partner_code: str | None = None
    language: str | None = Field(default=None, max_length=8)  # localizes line reasons


class QuoteCreateIn(QuotePreviewIn):
    journey_id: str | None = None


class QuotePatchIn(BaseModel):
    lines: list[CartLine] | None = None
    contract_months: int | None = Field(default=None, ge=1, le=60)
    profile: BusinessProfile | None = None
    language: str | None = Field(default=None, max_length=8)
