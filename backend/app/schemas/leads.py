"""Lead propensity contracts. OWNERSHIP: ml module. Additive changes only."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RiskTier = Literal["High Propensity", "Medium Risk", "High Risk"]


class LeadFeatures(BaseModel):
    """Features known at lead time (no post-outcome leakage)."""

    lead_source: str | None = None
    city_tier: int | None = None
    segment: str | None = None  # segment code ("micro") or dataset label
    business_type: str | None = None
    employee_count: int | None = None
    num_sites: int | None = None
    annual_turnover_band: str | None = None
    has_gstin: bool | None = None
    has_udyam: bool | None = None
    current_internet: str | None = None
    current_provider: str | None = None
    monthly_telecom_spend_inr: float | None = None
    preferred_language: str | None = None  # code ("hi") or name ("Hindi")
    contact_role: str | None = None
    state: str | None = None
    city: str | None = None
    products_of_interest: list[str] = Field(default_factory=list)
    stage_reached: str | None = None  # optional, for the stage-aware triage model
    drop_reason: str | None = None  # optional, steers recommended_action (triage)
    stage_detail: str | None = None  # optional, e.g. "KYC: Electricity bill older than 90 days"


class Factor(BaseModel):
    feature: str
    label: str  # human-readable, e.g. "No GSTIN"
    impact: float  # signed contribution to propensity (negative = risk)


class LeadScore(BaseModel):
    propensity_score: float  # 0..1 probability of activation
    risk_tier: RiskTier
    top_risk_factors: list[Factor] = Field(default_factory=list)
    top_positive_factors: list[Factor] = Field(default_factory=list)
    recommended_action: str
    model_version: str


class LeadScoreOut(LeadScore):
    """LeadScore + the plain-language expected-rate context (additive)."""

    base_rate: float = 0.0736
    expected_vs_base: float | None = None  # propensity / base rate (lift)
    missing_features: list[str] = Field(default_factory=list)
    lead_id: str | None = None
