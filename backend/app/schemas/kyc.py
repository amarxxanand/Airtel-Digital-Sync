"""KYC contracts consumed by other modules (orders, partner, frontend).

OWNERSHIP: kyc module. Additive changes only.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

KycDecision = Literal["PENDING", "APPROVED", "REJECTED", "NEEDS_REUPLOAD", "MANUAL_REVIEW"]
DocType = Literal["gst_certificate", "udyam_certificate", "signatory_id", "address_proof"]
DOC_TYPES: tuple[str, ...] = ("gst_certificate", "udyam_certificate", "signatory_id", "address_proof")


class KycSummary(BaseModel):
    """Verified identity facts an order needs. Identifiers are masked."""

    application_id: str
    journey_id: str | None = None
    quote_id: str | None = None
    decision: KycDecision
    decision_reasons: list[str] = Field(default_factory=list)
    business_name: str | None = None  # verified trade / enterprise name
    legal_name: str | None = None
    constitution: str | None = None
    signatory_name: str | None = None
    gstin_masked: str | None = None
    udyam_masked: str | None = None
    installation_address: str | None = None
    pin_code: str | None = None
    city: str | None = None
    state: str | None = None
    verified_at: datetime | None = None


# ---------------------------------------------------------------------------
# API contracts (additive). Identifiers in every response are masked.
# ---------------------------------------------------------------------------

AnomalySeverity = Literal["INFO", "CORRECTION", "MANUAL_REVIEW", "NEEDS_REUPLOAD", "REJECT"]


class ConsentIn(BaseModel):
    accepted: bool
    notice_version: str | None = None  # must equal the current notice version when given
    purposes: list[str] = Field(default_factory=lambda: ["telecom_kyc", "registry_verification"])


class KycApplicationCreate(BaseModel):
    journey_id: str | None = None
    quote_id: str | None = None
    language: str = "en"
    consent: ConsentIn


class SpecimenRunIn(BaseModel):
    journey_id: str | None = None
    quote_id: str | None = None
    language: str = "en"


class KycAnomaly(BaseModel):
    code: str
    severity: AnomalySeverity
    message: str
    remediation: str
    doc_type: str | None = None
    field: str | None = None
    suggestion: dict | None = None


class KycConsentOut(BaseModel):
    notice_version: str
    language: str
    purposes: list[str]
    accepted_at: datetime
    withdrawn_at: datetime | None = None
    active: bool


class KycDocumentOut(BaseModel):
    doc_type: str
    detected_type: str | None = None
    type_confidence: float | None = None
    readable: bool = True
    error: str | None = None
    quality: dict = Field(default_factory=dict)
    fields: dict = Field(default_factory=dict)  # masked
    confidence: dict = Field(default_factory=dict)
    size_bytes: int | None = None
    mime: str | None = None
    elapsed_ms: int | None = None
    uploaded_at: datetime | None = None
    retained_for_review: bool = False


class KycApplicationOut(BaseModel):
    application_id: str
    journey_id: str | None = None
    quote_id: str | None = None
    language: str = "en"
    status: str
    decision: KycDecision
    decision_text: str = ""
    decision_reasons: list[str] = Field(default_factory=list)
    consent: KycConsentOut | None = None
    documents: list[KycDocumentOut] = Field(default_factory=list)
    missing_documents: list[str] = Field(default_factory=list)
    report: dict | None = None  # verification report (masked): checks, anomalies, registry, timings
    created_at: datetime | None = None
    verified_at: datetime | None = None


class GstinLookupOut(BaseModel):
    found: bool
    gstin_masked: str | None = None
    format_valid: bool
    checksum_valid: bool
    state_from_code: str | None = None
    status: str | None = None
    legal_name: str | None = None
    trade_name: str | None = None
    constitution: str | None = None
    address: str | None = None
    state: str | None = None
    registration_date: str | None = None
    suggestion: dict | None = None
    note: str | None = None


class UdyamLookupOut(BaseModel):
    found: bool
    udyam_masked: str | None = None
    format_valid: bool
    state_from_code: str | None = None
    enterprise_name: str | None = None
    enterprise_type: str | None = None
    major_activity: str | None = None
    nic_description: str | None = None
    city: str | None = None
    state: str | None = None
    date_of_registration: str | None = None
    suggestion: dict | None = None
