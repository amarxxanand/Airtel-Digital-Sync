"""Document-type detection from the page title (first lines of OCR text)."""

from __future__ import annotations

from rapidfuzz import fuzz

from app.kyc.ocr import Line

TITLES: dict[str, tuple[str, ...]] = {
    "gst_certificate": ("GST Registration Certificate", "Form GST REG-06", "Goods and Services Tax"),
    "udyam_certificate": ("Udyam Registration Certificate", "Udyam Registration"),
    "signatory_id": ("Authorised Signatory ID", "Authorized Signatory ID", "Signatory ID"),
    "address_proof": ("Electricity Bill", "Electricity", "Utility Bill"),
}

# Field labels act as a fallback fingerprint when the title is damaged.
FINGERPRINTS: dict[str, tuple[str, ...]] = {
    "gst_certificate": ("GSTIN", "Legal name", "Date of liability", "Type of registration"),
    "udyam_certificate": ("Udyam reg. number", "Enterprise name", "Major activity"),
    "signatory_id": ("Designation", "For business", "ID no.", "Valid till"),
    "address_proof": ("Consumer no.", "Billed to", "Supply address", "Units consumed"),
}

DOC_LABELS = {
    "gst_certificate": "GST registration certificate",
    "udyam_certificate": "Udyam registration certificate",
    "signatory_id": "authorised signatory ID",
    "address_proof": "electricity bill (address proof)",
}


def detect_doc_type(lines: list[Line]) -> tuple[str | None, float]:
    """Return (doc_type, confidence 0-1)."""
    head = " ".join(ln.text for ln in lines[:3]).replace("Specimen:", " ")
    scores: dict[str, float] = {}
    for dt, titles in TITLES.items():
        scores[dt] = max(fuzz.partial_ratio(t.lower(), head.lower()) for t in titles) / 100.0
    # Prefer the most specific title: "Udyam Registration Certificate" also
    # partially matches "Registration Certificate" (GST) so add fingerprints.
    body = " ".join(ln.text for ln in lines).lower()
    for dt, labels in FINGERPRINTS.items():
        hits = sum(1 for lb in labels if fuzz.partial_ratio(lb.lower(), body) >= 90)
        scores[dt] = 0.6 * scores[dt] + 0.4 * (hits / len(labels))
    best = max(scores, key=lambda k: scores[k])
    conf = scores[best]
    if conf < 0.55:
        return None, round(conf, 2)
    return best, round(conf, 2)
