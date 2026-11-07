"""Shared, cross-module data contracts.

OWNERSHIP: platform (frozen). Module agents must NOT rename/remove fields here;
if a module needs more data, add it in that module's own schema file.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Languages (10 required by the brief). speech_locale = Web Speech API locale.
# ---------------------------------------------------------------------------
LanguageCode = Literal["en", "hi", "mr", "gu", "ta", "te", "kn", "bn", "pa", "ml"]

LANGUAGES: dict[str, dict[str, str]] = {
    "en": {"name": "English", "native": "English", "speech_locale": "en-IN"},
    "hi": {"name": "Hindi", "native": "हिन्दी", "speech_locale": "hi-IN"},
    "mr": {"name": "Marathi", "native": "मराठी", "speech_locale": "mr-IN"},
    "gu": {"name": "Gujarati", "native": "ગુજરાતી", "speech_locale": "gu-IN"},
    "ta": {"name": "Tamil", "native": "தமிழ்", "speech_locale": "ta-IN"},
    "te": {"name": "Telugu", "native": "తెలుగు", "speech_locale": "te-IN"},
    "kn": {"name": "Kannada", "native": "ಕನ್ನಡ", "speech_locale": "kn-IN"},
    "bn": {"name": "Bengali", "native": "বাংলা", "speech_locale": "bn-IN"},
    "pa": {"name": "Punjabi", "native": "ਪੰਜਾਬੀ", "speech_locale": "pa-IN"},
    "ml": {"name": "Malayalam", "native": "മലയാളം", "speech_locale": "ml-IN"},
}

# Map dataset `preferred_language` values -> codes.
LANGUAGE_NAME_TO_CODE: dict[str, str] = {v["name"].lower(): k for k, v in LANGUAGES.items()}

# ---------------------------------------------------------------------------
# Segments (case study Appendix A2). Codes match catalogue `target_segments`.
# ---------------------------------------------------------------------------
SegmentCode = Literal["micro", "prof", "multi", "mfg"]

SEGMENT_LABELS: dict[str, str] = {
    "micro": "Micro retail & services",
    "prof": "Professional offices",
    "multi": "Small multi-site businesses",
    "mfg": "Small manufacturers",
}
SEGMENT_LABEL_TO_CODE: dict[str, str] = {v.lower(): k for k, v in SEGMENT_LABELS.items()}


class Product(BaseModel):
    """One row of product_catalogue.csv, parsed."""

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


class BusinessProfile(BaseModel):
    """What the advisor learns about a business. All fields optional so the
    profile can be filled progressively during the conversation."""

    model_config = ConfigDict(extra="ignore")

    business_name: str | None = None
    business_type: str | None = None  # free text, e.g. "Pharmacy", "Dental clinic"
    segment: SegmentCode | None = None
    city: str | None = None
    state: str | None = None
    city_tier: Literal[1, 2] | None = None
    employee_count: int | None = Field(default=None, ge=1, le=100_000)
    num_sites: int | None = Field(default=None, ge=1, le=1_000)
    has_gstin: bool | None = None
    has_udyam: bool | None = None
    monthly_budget_inr: int | None = Field(default=None, ge=0)
    current_internet: str | None = None  # e.g. "Mobile hotspot", "Home broadband"
    current_monthly_spend_inr: int | None = Field(default=None, ge=0)
    pincode: str | None = Field(default=None, pattern=r"^[1-9]\d{5}$")  # site pincode, for the fibre feasibility check
    # Canonical need tags (see docs/ADVISOR_RULES.md), e.g. "upi_pos", "cctv".
    needs: list[str] = Field(default_factory=list)
    pain_points: list[str] = Field(default_factory=list)
    # Quantity slots: pos_counters, cameras, vehicles, machines, devices,
    # email_users, mobile_lines.
    quantities: dict[str, int] = Field(default_factory=dict)
    preferred_language: LanguageCode = "en"


class CartLine(BaseModel):
    product_id: str
    quantity: int = Field(default=1, ge=1, le=500)


class EligibilityIssue(BaseModel):
    """Why a product cannot be (or should not be) in a given cart."""

    product_id: str
    # CITY_TIER | MIN_EMPLOYEES | MIN_SITES | REQUIRES_GSTIN | REQUIRES_BASE |
    # UNKNOWN_PRODUCT | CONTRACT_TOO_SHORT | QUANTITY
    code: str
    message: str
    severity: Literal["error", "warning"] = "error"


class ApiError(BaseModel):
    detail: str
