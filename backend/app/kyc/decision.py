"""Anomaly model, severity catalogue and decision precedence.

Precedence: any REJECT -> REJECTED; else any NEEDS_REUPLOAD -> NEEDS_REUPLOAD;
else any MANUAL_REVIEW / CORRECTION -> MANUAL_REVIEW; else APPROVED.
INFO anomalies never change the decision (e.g. known Udyam registry noise).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

SEVERITY_RANK = {"REJECT": 4, "NEEDS_REUPLOAD": 3, "MANUAL_REVIEW": 2, "CORRECTION": 1, "INFO": 0}

# code -> (default severity, short reason used for decision summaries / journey stage_detail)
CATALOGUE: dict[str, tuple[str, str]] = {
    # document quality / completeness
    "DOC_UNREADABLE_BLUR": ("NEEDS_REUPLOAD", "Document photo too blurry to read"),
    "DOC_UNREADABLE": ("NEEDS_REUPLOAD", "Document file could not be read"),
    "DOC_LOW_RESOLUTION": ("INFO", "Low-resolution document"),
    "DOC_ROTATED": ("INFO", "Document was tilted and auto-straightened"),
    "WRONG_DOC_TYPE": ("NEEDS_REUPLOAD", "Wrong document uploaded"),
    "DOC_TYPE_UNRECOGNISED": ("NEEDS_REUPLOAD", "Document type not recognised"),
    "FIELD_UNREADABLE": ("NEEDS_REUPLOAD", "Some fields could not be read"),
    "GST_DOC_MISSING": ("NEEDS_REUPLOAD", "GST certificate missing"),
    "UDYAM_DOC_MISSING": ("MANUAL_REVIEW", "Udyam certificate missing"),
    "SIGNATORY_DOC_MISSING": ("NEEDS_REUPLOAD", "Authorised signatory ID missing"),
    "ADDRESS_PROOF_MISSING": ("NEEDS_REUPLOAD", "Address proof missing"),
    # GSTIN
    "GSTIN_MISSING": ("NEEDS_REUPLOAD", "GSTIN not found on the certificate"),
    "GSTIN_INVALID_FORMAT": ("NEEDS_REUPLOAD", "GSTIN format invalid"),
    "GSTIN_CHECKSUM_FAIL": ("CORRECTION", "GSTIN check digit does not match"),
    "GSTIN_TYPO_SUSPECTED": ("CORRECTION", "GSTIN looks mistyped"),
    "GSTIN_NOT_FOUND": ("MANUAL_REVIEW", "GSTIN not found in the GST registry"),
    "GSTIN_OCR_CORRECTED": ("INFO", "GSTIN characters disambiguated with the checksum"),
    "GSTIN_CANCELLED": ("REJECT", "GST registration is cancelled"),
    "GSTIN_SUSPENDED": ("REJECT", "GST registration is suspended"),
    "GSTIN_STATE_MISMATCH": ("MANUAL_REVIEW", "GSTIN state code does not match the address"),
    "REGISTRY_MISMATCH": ("REJECT", "GST certificate contradicts the GST registry"),
    "LEGAL_NAME_MISMATCH": ("REJECT", "Legal name on GST certificate is inconsistent"),
    # Udyam
    "UDYAM_NUMBER_MISSING": ("NEEDS_REUPLOAD", "Udyam registration number missing"),
    "UDYAM_INVALID_FORMAT": ("NEEDS_REUPLOAD", "Udyam number format invalid"),
    "UDYAM_STATE_MISMATCH": ("MANUAL_REVIEW", "Udyam state code does not match"),
    "UDYAM_NOT_FOUND": ("MANUAL_REVIEW", "Udyam number not found in the registry"),
    "UDYAM_REGISTRY_MISMATCH": ("MANUAL_REVIEW", "Udyam certificate differs from the Udyam registry"),
    "UDYAM_DATE_DIFFERS": ("INFO", "Udyam registration date differs from registry (known registry lag)"),
    "UDYAM_ACTIVITY_DIFFERS": ("INFO", "Udyam major activity differs from registry (known registry noise)"),
    "UDYAM_AUTOFILLED": ("CORRECTION", "Udyam number auto-filled from the registry"),
    # cross-document
    "BUSINESS_NAME_MISMATCH": ("MANUAL_REVIEW", "Business name differs across documents"),
    "LOCATION_MISMATCH": ("MANUAL_REVIEW", "City / state differs across documents"),
    "ADDRESS_MISMATCH": ("MANUAL_REVIEW", "Bill address differs from the GST address"),
    "PIN_MISMATCH": ("MANUAL_REVIEW", "PIN code differs across documents"),
    "ADDRESS_PROOF_EXPIRED": ("NEEDS_REUPLOAD", "Electricity bill older than 90 days"),
    "ADDRESS_PROOF_DATE_INVALID": ("NEEDS_REUPLOAD", "Electricity bill date invalid"),
    # signatory
    "SIGNATORY_NOT_AUTHORISED": ("MANUAL_REVIEW", "Signatory is not authorised to sign for the business"),
    "SIGNATORY_ROLE_MISMATCH": ("MANUAL_REVIEW", "Signatory role does not fit the business constitution"),
    "SIGNATORY_NAME_MISMATCH": ("MANUAL_REVIEW", "Signatory is not the proprietor named on the GST certificate"),
    "SIGNATORY_ID_EXPIRED": ("NEEDS_REUPLOAD", "Signatory ID has expired"),
    "SIGNATORY_ID_INVALID": ("NEEDS_REUPLOAD", "Signatory ID number invalid"),
}


@dataclass
class Anomaly:
    code: str
    severity: str
    message: str
    remediation: str
    doc_type: str | None = None
    field: str | None = None
    suggestion: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make(code: str, message: str, remediation: str, *, doc_type: str | None = None, field: str | None = None,
         suggestion: dict[str, Any] | None = None, severity: str | None = None) -> Anomaly:
    sev = severity or CATALOGUE[code][0]
    return Anomaly(code=code, severity=sev, message=message, remediation=remediation, doc_type=doc_type,
                   field=field, suggestion=suggestion)


def decide(anomalies: list[Anomaly]) -> str:
    sevs = {a.severity for a in anomalies}
    if "REJECT" in sevs:
        return "REJECTED"
    if "NEEDS_REUPLOAD" in sevs:
        return "NEEDS_REUPLOAD"
    if sevs & {"MANUAL_REVIEW", "CORRECTION"}:
        return "MANUAL_REVIEW"
    return "APPROVED"


def ranked(anomalies: list[Anomaly]) -> list[Anomaly]:
    """Most severe first (stable within a severity)."""
    return sorted(anomalies, key=lambda a: -SEVERITY_RANK.get(a.severity, 0))


def reasons(anomalies: list[Anomaly]) -> list[str]:
    out: list[str] = []
    for a in ranked(anomalies):
        if a.severity == "INFO":
            continue
        r = CATALOGUE.get(a.code, ("", a.message))[1]
        if r not in out:
            out.append(r)
    return out


DECISION_TEXT = {
    "APPROVED": "Verified: your documents match the government registries.",
    "REJECTED": "We cannot accept this application with these documents.",
    "NEEDS_REUPLOAD": "Almost there: please re-upload the document(s) listed below.",
    "MANUAL_REVIEW": "A KYC officer will review your application (usually within 1 working day).",
    "PENDING": "Upload your documents to start verification.",
}
