"""Smart KYC service layer.

OWNERSHIP: kyc agent. CONTRACT (used by orders, partner):
    get_application_summary(db, application_id) -> KycSummary | None

Flow: consent (DPDP) -> upload documents (processed in memory, fields stored
masked + encrypted) -> verify (registry + cross-document checks -> decision)
-> optional withdrawal (erasure). Raw bytes are only persisted, encrypted, for
applications that end in MANUAL_REVIEW, and purged after the retention window.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import business_today
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.events import track_event, update_journey
from app.core.ids import new_id
from app.core.privacy import (
    decrypt_bytes,
    encrypt_bytes,
    hash_pii,
    mask_gstin,
    mask_id_number,
    mask_number,
    mask_udyam,
    redact_text,
    sha256_bytes,
)
from app.kyc import consent_texts, crosscheck, decision, ocr, pipeline, specimens
from app.kyc.classify import DOC_LABELS
from app.kyc.models import AuditLog, ConsentRecord, KycApplication, KycDocument
from app.schemas.kyc import DOC_TYPES, ConsentIn, KycSummary

log = logging.getLogger("app.kyc")

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_FORMATS = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp", "pdf": "application/pdf"}
REQUIRED_DOCS = ("gst_certificate", "signatory_id", "address_proof")  # Udyam optional (registry auto-fill)
PENDING_BLOB_TTL_S = 2 * 3600


class KycError(Exception):
    status_code = 400

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class ConsentRequired(KycError):
    status_code = 403


class NotFound(KycError):
    status_code = 404


# ---------------------------------------------------------------------------
# In-memory holding area for raw bytes between upload and verify. Raw documents
# never touch disk unless the application ends in MANUAL_REVIEW.
# ---------------------------------------------------------------------------
_pending_lock = threading.Lock()
_pending: dict[tuple[str, str], tuple[bytes, str, float]] = {}


def _hold(app_id: str, doc_type: str, data: bytes, mime: str) -> None:
    now = time.monotonic()
    with _pending_lock:
        for k in [k for k, v in _pending.items() if now - v[2] > PENDING_BLOB_TTL_S]:
            _pending.pop(k, None)
        _pending[(app_id, doc_type)] = (data, mime, now)


def _release(app_id: str) -> dict[str, tuple[bytes, str]]:
    with _pending_lock:
        keys = [k for k in _pending if k[0] == app_id]
        out = {}
        for k in keys:
            data, mime, _ts = _pending.pop(k)
            out[k[1]] = (data, mime)
        return out


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
IDENTIFIER_MASKS = {
    "gstin": mask_gstin,
    "udyam_number": mask_udyam,
    "id_number": mask_id_number,
    "consumer_number": mask_number,
}


def mask_fields(fields: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in (fields or {}).items():
        fn = IDENTIFIER_MASKS.get(k)
        out[k] = fn(v) if (fn and v) else v
    return out


def _enc_json(obj: Any) -> bytes:
    return encrypt_bytes(json.dumps(obj, default=str).encode())


def _dec_json(blob: bytes | None) -> Any:
    if not blob:
        return None
    return json.loads(decrypt_bytes(blob).decode())


def _audit(db: Session, application_id: str | None, action: str, detail: str = "", actor: str = "customer") -> None:
    db.add(AuditLog(application_id=application_id, action=action, detail=redact_text(detail)[:2000], actor=actor))


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def get_application(db: Session, application_id: str) -> KycApplication:
    app = db.get(KycApplication, application_id)
    if app is None:
        raise NotFound("KYC application not found")
    return app


def active_consent(db: Session, application_id: str) -> ConsentRecord | None:
    return db.scalars(
        select(ConsentRecord)
        .where(ConsentRecord.application_id == application_id, ConsentRecord.withdrawn_at.is_(None))
        .order_by(ConsentRecord.accepted_at.desc())
    ).first()


def latest_consent(db: Session, application_id: str) -> ConsentRecord | None:
    return db.scalars(
        select(ConsentRecord).where(ConsentRecord.application_id == application_id)
        .order_by(ConsentRecord.accepted_at.desc())
    ).first()


def _require_consent(db: Session, application_id: str) -> ConsentRecord:
    c = active_consent(db, application_id)
    if c is None:
        raise ConsentRequired("Active DPDP consent is required before documents can be uploaded or verified")
    return c


def current_documents(db: Session, application_id: str) -> list[KycDocument]:
    return list(db.scalars(
        select(KycDocument)
        .where(KycDocument.application_id == application_id, KycDocument.superseded.is_(False))
        .order_by(KycDocument.uploaded_at)
    ))


def sniff_upload(data: bytes, declared_mime: str | None = None) -> str:
    """Validate size + type by magic bytes. Returns the canonical MIME."""
    from app.kyc.preprocess import sniff_format

    if not data:
        raise KycError("Empty file", 400)
    if len(data) > MAX_UPLOAD_BYTES:
        raise KycError("File too large (maximum 10 MB)", 413)
    fmt = sniff_format(data)
    if fmt not in ALLOWED_FORMATS:
        raise KycError("Unsupported file type: upload a PNG, JPEG, WEBP or PDF", 415)
    return ALLOWED_FORMATS[fmt]


# ---------------------------------------------------------------------------
# lifecycle
# ---------------------------------------------------------------------------


def create_application(
    db: Session,
    *,
    consent: ConsentIn,
    language: str = "en",
    journey_id: str | None = None,
    quote_id: str | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    actor: str = "customer",
) -> KycApplication:
    settings = get_settings()
    if not consent.accepted:
        raise ConsentRequired("Consent must be accepted before starting KYC")
    if consent.notice_version and consent.notice_version != settings.consent_notice_version:
        raise ConsentRequired(
            f"Consent was given for notice version {consent.notice_version}; please review and accept the current "
            f"notice ({settings.consent_notice_version})")
    purposes = [p for p in dict.fromkeys(consent.purposes or []) if p]
    missing = consent_texts.REQUIRED_PURPOSES - set(purposes)
    if missing:
        raise ConsentRequired(f"Consent must cover the required purposes: {', '.join(sorted(missing))}")
    unknown = set(purposes) - {p["id"] for p in consent_texts.PURPOSES}
    if unknown:
        raise KycError(f"Unknown consent purpose(s): {', '.join(sorted(unknown))}", 422)
    lang = language if language in consent_texts.NOTICES else "en"
    app = KycApplication(id=new_id("KYC"), journey_id=journey_id or None, quote_id=quote_id or None, language=lang)
    db.add(app)
    db.add(ConsentRecord(application_id=app.id, notice_version=settings.consent_notice_version, language=lang,
                         purposes=purposes, ip_hash=hash_pii(ip), ua_hash=hash_pii(user_agent)))
    _audit(db, app.id, "consent_given", f"notice {settings.consent_notice_version} lang={lang} purposes={purposes}",
           actor)
    db.flush()
    track_event(db, journey_id, "kyc_started", "kyc_consent_given",
                {"application_id": app.id, "notice_version": settings.consent_notice_version, "language": lang},
                actor=actor)
    update_journey(db, journey_id, kyc_application_id=app.id)
    db.commit()
    return app


def add_document(db: Session, application_id: str, doc_type: str, data: bytes, mime: str | None = None,
                 *, actor: str = "customer") -> KycDocument:
    app = get_application(db, application_id)
    _require_consent(db, application_id)
    if doc_type not in DOC_TYPES:
        raise KycError(f"doc_type must be one of: {', '.join(DOC_TYPES)}", 422)
    canonical_mime = sniff_upload(data, mime)
    res = pipeline.process_document(doc_type, data)
    for old in db.scalars(select(KycDocument).where(
            KycDocument.application_id == application_id, KycDocument.doc_type == doc_type,
            KycDocument.superseded.is_(False))):
        old.superseded = True
        old.fields_enc = None
        _delete_blob(old)
    doc = KycDocument(
        application_id=application_id,
        doc_type=doc_type,
        sha256=sha256_bytes(data),
        size_bytes=len(data),
        mime=canonical_mime,
        detected_type=res.detected_type,
        type_confidence=res.type_confidence,
        readable=res.readable,
        quality={**res.quality, **({"error": res.error} if res.error else {})},
        fields_masked=mask_fields(res.fields),
        confidence=res.confidence,
        fields_enc=_enc_json(asdict(res)),
        elapsed_ms=res.elapsed_ms,
    )
    db.add(doc)
    _hold(application_id, doc_type, data, canonical_mime)
    if app.status == "consented":
        app.status = "documents"
    # A new document invalidates a previous verdict.
    if app.decision != "PENDING":
        app.decision = "PENDING"
        app.verified_at = None
    _audit(db, application_id, "document_uploaded",
           f"{doc_type} sha256={doc.sha256[:12]} size={len(data)} detected={res.detected_type} "
           f"readable={res.readable} ms={res.elapsed_ms}", actor)
    track_event(db, app.journey_id, "kyc_document_uploaded", "kyc_document_uploaded",
                {"application_id": application_id, "doc_type": doc_type, "detected_type": res.detected_type,
                 "readable": res.readable}, actor=actor)
    db.commit()
    return doc


def _doc_result(doc: KycDocument) -> pipeline.DocResult | None:
    data = _dec_json(doc.fields_enc)
    if not data:
        return None
    return pipeline.DocResult(**data)


def verify_application(db: Session, application_id: str, *, actor: str = "customer") -> KycApplication:
    t0 = time.perf_counter()
    app = get_application(db, application_id)
    _require_consent(db, application_id)
    docs = current_documents(db, application_id)
    if not docs:
        raise KycError("Upload at least one document before verification", 409)
    results: dict[str, pipeline.DocResult | None] = {dt: None for dt in DOC_TYPES}
    for d in docs:
        results[d.doc_type] = _doc_result(d)
    cc = crosscheck.run_crosscheck(results)
    dec = decision.decide(cc.anomalies)
    reasons = decision.reasons(cc.anomalies)
    now = utcnow()
    app.decision = dec
    app.decision_reasons = reasons
    app.status = "verified"
    app.verified_at = now
    app.facts_enc = _enc_json({"facts": cc.facts, "registry": cc.registry})
    app.report = build_report(app, docs, results, cc, dec, reasons,
                              verify_ms=int((time.perf_counter() - t0) * 1000))
    # DPDP: keep an encrypted copy of the raw documents only for human review.
    held = _release(application_id)
    if dec == "MANUAL_REVIEW":
        purge_after = now + timedelta(days=get_settings().upload_retention_days)
        for d in docs:
            item = held.get(d.doc_type)
            if item is None:
                continue
            path = _blob_path(application_id, d)
            path.write_bytes(encrypt_bytes(item[0]))
            d.stored_blob_path = str(path)
            d.purge_after = purge_after
        _audit(db, application_id, "documents_retained_for_review",
               f"{sum(1 for d in docs if d.stored_blob_path)} encrypted until {purge_after.date()}", "system")
    _audit(db, application_id, "verified", f"decision={dec} codes={[a.code for a in cc.anomalies]}", actor)
    if dec == "APPROVED":
        track_event(db, app.journey_id, "kyc_verified", "kyc_verified",
                    {"application_id": application_id, "decision": dec}, actor=actor, stage_detail="KYC verified")
    else:
        top = reasons[0] if reasons else dec
        track_event(db, app.journey_id, "kyc_failed", "kyc_failed",
                    {"application_id": application_id, "decision": dec,
                     "codes": sorted({a.code for a in cc.anomalies if a.severity != "INFO"})},
                    actor=actor, stage_detail=top)
    update_journey(db, app.journey_id, kyc_application_id=application_id)
    if cc.facts.get("business_name"):
        from app.core.events import get_journey

        j = get_journey(db, app.journey_id)
        if j is not None and not j.business_name:
            update_journey(db, app.journey_id, business_name=cc.facts["business_name"])
    db.commit()
    return app


def withdraw_consent(db: Session, application_id: str, *, actor: str = "customer") -> KycApplication:
    """DPDP withdrawal: erase documents, blobs and extracted data; keep a minimal audit row."""
    app = get_application(db, application_id)
    now = utcnow()
    for c in db.scalars(select(ConsentRecord).where(ConsentRecord.application_id == application_id,
                                                    ConsentRecord.withdrawn_at.is_(None))):
        c.withdrawn_at = now
    docs = list(db.scalars(select(KycDocument).where(KycDocument.application_id == application_id)))
    for d in docs:
        _delete_blob(d)
        db.delete(d)
    _release(application_id)
    app.report = None
    app.facts_enc = None
    app.decision_reasons = None
    app.decision = "PENDING"
    app.status = "withdrawn"
    app.withdrawn_at = now
    _audit(db, application_id, "consent_withdrawn", f"erased {len(docs)} document record(s)", actor)
    track_event(db, app.journey_id, "kyc_failed", "kyc_consent_withdrawn", {"application_id": application_id},
                actor=actor, stage_detail="KYC consent withdrawn")
    db.commit()
    return app


# ---------------------------------------------------------------------------
# blobs / retention
# ---------------------------------------------------------------------------


def _blob_path(application_id: str, doc: KycDocument) -> Path:
    d = get_settings().var_dir / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{application_id}_{doc.doc_type}_{doc.sha256[:12]}.enc"


def _delete_blob(doc: KycDocument) -> None:
    if doc.stored_blob_path:
        try:
            Path(doc.stored_blob_path).unlink(missing_ok=True)
        except OSError:  # pragma: no cover
            log.warning("could not delete blob for application %s", doc.application_id)
        doc.stored_blob_path = None
        doc.purge_after = None


def purge_expired(db: Session, now: datetime | None = None) -> int:
    now = now or utcnow()
    n = 0
    for d in db.scalars(select(KycDocument).where(KycDocument.stored_blob_path.is_not(None))):
        pa = _aware(d.purge_after)
        if pa is not None and pa <= now:
            _delete_blob(d)
            _audit(db, d.application_id, "blob_purged", f"{d.doc_type} retention elapsed", "system")
            n += 1
    db.commit()
    return n


def load_retained_document(db: Session, application_id: str, doc_type: str) -> bytes | None:
    """Reviewer access to the encrypted copy (MANUAL_REVIEW only)."""
    for d in current_documents(db, application_id):
        if d.doc_type == doc_type and d.stored_blob_path and Path(d.stored_blob_path).exists():
            return decrypt_bytes(Path(d.stored_blob_path).read_bytes())
    return None


# ---------------------------------------------------------------------------
# report / views
# ---------------------------------------------------------------------------


def _mask_suggestion(s: dict | None, original: str | None = None) -> dict | None:
    if not s:
        return s
    out = dict(s)
    if out.get("gstin"):
        g = out.pop("gstin")
        out["gstin_masked"] = mask_gstin(g)
        if original and len(original) == len(g):
            diffs = [(i, a, b) for i, (a, b) in enumerate(zip(original, g)) if a != b]
            out["changes"] = [{"position": i + 1, "from": a, "to": b} for i, a, b in diffs]
    if out.get("udyam_number"):
        out["udyam_masked"] = mask_udyam(out.pop("udyam_number"))
    return out


def build_report(app: KycApplication, docs: list[KycDocument], results: dict[str, pipeline.DocResult | None],
                 cc: crosscheck.CrossCheckResult, dec: str, reasons: list[str], verify_ms: int = 0) -> dict:
    gstin_read = (cc.fields.get("gst_certificate") or {}).get("gstin")
    anomalies = []
    for a in decision.ranked(cc.anomalies):
        d = a.to_dict()
        d["message"] = redact_text(d["message"])
        d["remediation"] = redact_text(d["remediation"])
        d["suggestion"] = _mask_suggestion(d.get("suggestion"), gstin_read)
        anomalies.append(d)
    doc_views = {}
    for dt in DOC_TYPES:
        r = results.get(dt)
        if r is None:
            continue
        doc_views[dt] = {
            "detected_type": r.detected_type,
            "type_confidence": r.type_confidence,
            "readable": r.readable,
            "quality": r.quality,
            "fields": mask_fields(cc.fields.get(dt) or r.fields),
            "confidence": r.confidence,
            "elapsed_ms": r.elapsed_ms,
        }
    reg = {}
    if cc.registry.get("gst"):
        g = dict(cc.registry["gst"])
        g["gstin_masked"] = mask_gstin(g.pop("gstin"))
        reg["gst"] = g
    if cc.registry.get("udyam"):
        u = dict(cc.registry["udyam"])
        u["udyam_masked"] = mask_udyam(u.pop("udyam_number"))
        reg["udyam"] = u
    if "gstin_resolution" in cc.registry:
        reg["gstin_resolution"] = cc.registry["gstin_resolution"]
    if cc.registry.get("udyam_autofilled"):
        reg["udyam_autofilled"] = True
    f = cc.facts
    verified = {
        "business_name": f.get("business_name"),
        "legal_name": f.get("legal_name"),
        "constitution": f.get("constitution"),
        "signatory_name": f.get("signatory_name"),
        "signatory_designation": f.get("signatory_designation"),
        "gstin_masked": mask_gstin(f.get("gstin")),
        "udyam_masked": mask_udyam(f.get("udyam_number")),
        "installation_address": f.get("installation_address"),
        "pin_code": f.get("pin_code"),
        "city": f.get("city"),
        "state": f.get("state"),
    }
    doc_ms = {dt: r.elapsed_ms for dt, r in results.items() if r is not None}
    return {
        "decision": dec,
        "decision_text": decision.DECISION_TEXT.get(dec, ""),
        "reasons": reasons,
        "anomalies": anomalies,
        "checks": [c.to_dict() for c in cc.checks],
        "documents": doc_views,
        "missing_documents": [dt for dt in DOC_TYPES if results.get(dt) is None],
        "registry": reg,
        "verified": verified,
        "reference_date": business_today().isoformat(),
        "timings": {"documents_ms": doc_ms, "ocr_total_ms": sum(doc_ms.values()), "verify_ms": verify_ms},
        "engine": {"ocr": f"tesseract {ocr.engine_version() or 'n/a'}", "pipeline": "udyam-kyc/1.0"},
    }


def application_view(db: Session, app: KycApplication) -> dict[str, Any]:
    """API representation (identifiers masked)."""
    c = latest_consent(db, app.id)
    docs = current_documents(db, app.id)
    present = {d.doc_type for d in docs}
    return {
        "application_id": app.id,
        "journey_id": app.journey_id,
        "quote_id": app.quote_id,
        "language": app.language,
        "status": app.status,
        "decision": app.decision,
        "decision_text": decision.DECISION_TEXT.get(app.decision, ""),
        "decision_reasons": app.decision_reasons or [],
        "consent": None if c is None else {
            "notice_version": c.notice_version,
            "language": c.language,
            "purposes": c.purposes or [],
            "accepted_at": c.accepted_at,
            "withdrawn_at": c.withdrawn_at,
            "active": c.withdrawn_at is None,
        },
        "documents": [document_view(d) for d in docs],
        "missing_documents": [dt for dt in DOC_TYPES if dt not in present],
        "report": app.report,
        "created_at": app.created_at,
        "verified_at": app.verified_at,
    }


def document_view(d: KycDocument) -> dict[str, Any]:
    q = dict(d.quality or {})
    err = q.pop("error", None)
    return {
        "doc_type": d.doc_type,
        "detected_type": d.detected_type,
        "type_confidence": d.type_confidence,
        "readable": d.readable,
        "error": err,
        "quality": q,
        "fields": d.fields_masked or {},
        "confidence": d.confidence or {},
        "size_bytes": d.size_bytes,
        "mime": d.mime,
        "elapsed_ms": d.elapsed_ms,
        "uploaded_at": d.uploaded_at,
        "retained_for_review": bool(d.stored_blob_path),
    }


def get_application_summary(db: Session, application_id: str) -> KycSummary | None:
    """Return the verified summary of a KYC application, or None if unknown.

    Orders may only be placed when ``decision == 'APPROVED'``. Verified identity
    facts are included only for approved applications; identifiers are masked.
    """
    app = db.get(KycApplication, application_id)
    if app is None:
        return None
    summary = KycSummary(
        application_id=app.id,
        journey_id=app.journey_id,
        quote_id=app.quote_id,
        decision=app.decision,  # type: ignore[arg-type]
        decision_reasons=list(app.decision_reasons or []),
        verified_at=_aware(app.verified_at),
    )
    if app.decision != "APPROVED" or app.status == "withdrawn":
        if app.status == "withdrawn":
            summary.decision_reasons = ["KYC consent withdrawn"]
        return summary
    data = _dec_json(app.facts_enc) or {}
    f = data.get("facts") or {}
    summary.business_name = f.get("business_name")
    summary.legal_name = f.get("legal_name")
    summary.constitution = f.get("constitution")
    summary.signatory_name = f.get("signatory_name")
    summary.gstin_masked = mask_gstin(f.get("gstin"))
    summary.udyam_masked = mask_udyam(f.get("udyam_number"))
    summary.installation_address = f.get("installation_address")
    summary.pin_code = f.get("pin_code")
    summary.city = f.get("city")
    summary.state = f.get("state")
    return summary


# ---------------------------------------------------------------------------
# demo: specimens + benchmark
# ---------------------------------------------------------------------------


def list_specimens() -> list[dict[str, Any]]:
    exp = specimens.expected()
    out = []
    for aid, files in sorted(specimens.specimen_files().items()):
        e = exp.get(aid, {})
        gst = (e.get("expected_fields") or {}).get("gst_certificate") or {}
        udy = (e.get("expected_fields") or {}).get("udyam_certificate") or {}
        out.append({
            "applicant_id": aid,
            "business_name": gst.get("trade_name") or udy.get("enterprise_name"),
            "documents": [dt for dt in DOC_TYPES if dt in files],
            "missing_documents": [dt for dt in DOC_TYPES if dt not in files],
            "expected_decision": e.get("expected_decision"),
            "planted_problem": e.get("planted_problem_summary"),
        })
    return out


def run_specimen(db: Session, applicant_id: str, journey_id: str | None = None, quote_id: str | None = None,
                 language: str = "en") -> KycApplication:
    """Run the full consent -> upload -> verify flow on a K01-K12 specimen set."""
    aid = applicant_id.upper()
    try:
        files = specimens.load_specimen(aid)
    except KeyError as exc:
        raise NotFound(f"Unknown specimen {applicant_id}") from exc
    app = create_application(db, consent=ConsentIn(accepted=True), language=language, journey_id=journey_id,
                             quote_id=quote_id, actor="system")
    app.specimen_id = aid
    # Process the documents in parallel, then record them (same as add_document).
    results = pipeline.process_many(files)
    for dt, data in files.items():
        _store_processed(db, app, dt, data, results[dt])
    db.commit()
    return verify_application(db, app.id, actor="system")


def _store_processed(db: Session, app: KycApplication, doc_type: str, data: bytes, res: pipeline.DocResult) -> None:
    doc = KycDocument(
        application_id=app.id, doc_type=doc_type, sha256=sha256_bytes(data), size_bytes=len(data),
        mime=sniff_upload(data), detected_type=res.detected_type, type_confidence=res.type_confidence,
        readable=res.readable, quality={**res.quality, **({"error": res.error} if res.error else {})},
        fields_masked=mask_fields(res.fields), confidence=res.confidence, fields_enc=_enc_json(asdict(res)),
        elapsed_ms=res.elapsed_ms,
    )
    db.add(doc)
    _hold(app.id, doc_type, data, doc.mime)
    app.status = "documents"
    _audit(db, app.id, "document_uploaded", f"{doc_type} (specimen) detected={res.detected_type}", "system")
    track_event(db, app.journey_id, "kyc_document_uploaded", "kyc_document_uploaded",
                {"application_id": app.id, "doc_type": doc_type, "detected_type": res.detected_type},
                actor="system")


def benchmark(ids: list[str] | None = None) -> dict[str, Any]:
    """K01-K12 expected vs actual (no persistence). Identifiers in mismatches are masked."""
    b = specimens.run_benchmark(ids)
    for r in b["rows"]:
        for m in r["field_mismatches"]:
            fn = IDENTIFIER_MASKS.get(m["field"])
            if fn:
                m["expected"], m["actual"] = fn(m["expected"]), fn(m["actual"]) if m["actual"] else None
    return b


def doc_label(doc_type: str) -> str:
    return DOC_LABELS.get(doc_type, doc_type)
