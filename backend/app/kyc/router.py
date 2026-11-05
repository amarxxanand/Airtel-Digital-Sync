"""HTTP routes for the kyc module. OWNERSHIP: kyc agent.

Every response masks identifiers (GSTIN, Udyam, ID and consumer numbers).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.privacy import mask_gstin, mask_udyam
from app.kyc import consent_texts, registry, service, validators
from app.schemas.kyc import (
    GstinLookupOut,
    KycApplicationCreate,
    KycApplicationOut,
    KycDocumentOut,
    SpecimenRunIn,
    UdyamLookupOut,
)

router = APIRouter(prefix="/api/v1/kyc", tags=["kyc"])


def _raise(exc: service.KycError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


def _client(request: Request) -> tuple[str | None, str | None]:
    fwd = request.headers.get("x-forwarded-for")
    ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else None)
    return ip, request.headers.get("user-agent")


@router.get("/consent/notice")
def consent_notice(lang: str = Query("en", max_length=8)) -> dict:
    """DPDP notice: versioned, purpose-limited, retention, masking, rights."""
    return consent_texts.notice(lang)


@router.post("/applications", response_model=KycApplicationOut, status_code=201)
def create_application(body: KycApplicationCreate, request: Request, db: Session = Depends(get_db)) -> dict:
    ip, ua = _client(request)
    try:
        app = service.create_application(db, consent=body.consent, language=body.language,
                                          journey_id=body.journey_id, quote_id=body.quote_id, ip=ip, user_agent=ua)
    except service.KycError as exc:
        _raise(exc)
    return service.application_view(db, app)


@router.post("/applications/{application_id}/documents", response_model=KycDocumentOut, status_code=201)
async def upload_document(
    application_id: str,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    # Consent + existence are checked before reading the body into memory.
    try:
        service.get_application(db, application_id)
        if service.active_consent(db, application_id) is None:
            raise service.ConsentRequired("Active DPDP consent is required before documents can be uploaded")
    except service.KycError as exc:
        _raise(exc)
    data = await file.read(service.MAX_UPLOAD_BYTES + 1)
    await file.close()
    try:
        doc = await run_in_threadpool(service.add_document, db, application_id, doc_type, data, file.content_type)
    except service.KycError as exc:
        _raise(exc)
    return service.document_view(doc)


@router.post("/applications/{application_id}/verify", response_model=KycApplicationOut)
async def verify_application(application_id: str, db: Session = Depends(get_db)) -> dict:
    try:
        app = await run_in_threadpool(service.verify_application, db, application_id)
    except service.KycError as exc:
        _raise(exc)
    return service.application_view(db, app)


@router.get("/applications/{application_id}", response_model=KycApplicationOut)
def get_application(application_id: str, db: Session = Depends(get_db)) -> dict:
    try:
        app = service.get_application(db, application_id)
    except service.KycError as exc:
        _raise(exc)
    return service.application_view(db, app)


@router.post("/applications/{application_id}/withdraw-consent", response_model=KycApplicationOut)
def withdraw_consent(application_id: str, db: Session = Depends(get_db)) -> dict:
    try:
        app = service.withdraw_consent(db, application_id)
    except service.KycError as exc:
        _raise(exc)
    return service.application_view(db, app)


@router.get("/gstin-lookup/{gstin}", response_model=GstinLookupOut)
def gstin_lookup(gstin: str) -> dict:
    raw = gstin.strip().upper()
    res = registry.resolve_gstin(raw)
    rec = res.record
    out: dict = {
        "found": rec is not None,
        "gstin_masked": mask_gstin(res.value or raw),
        "format_valid": validators.gstin_format_valid(res.value),
        "checksum_valid": validators.gstin_checksum_valid(res.value),
        "state_from_code": validators.gstin_state(res.value),
    }
    if rec:
        out.update(status=rec.get("status"), legal_name=rec.get("legal_name"), trade_name=rec.get("trade_name"),
                   constitution=rec.get("constitution"), address=rec.get("principal_place_of_business"),
                   state=rec.get("state"), registration_date=rec.get("registration_date"))
        if res.status == "ocr_corrected":
            out["note"] = "Look-alike characters were resolved using the GSTIN check digit."
    if res.suggestion:
        srec = res.suggestion_record or {}
        diffs = [{"position": i + 1, "from": a, "to": b}
                 for i, (a, b) in enumerate(zip(res.value, res.suggestion)) if a != b]
        out["suggestion"] = {"gstin_masked": mask_gstin(res.suggestion), "changes": diffs,
                             "legal_name": srec.get("legal_name"), "status": srec.get("status")}
        out["note"] = "This GSTIN fails the check-digit test; did you mean the suggested GSTIN?"
    elif not rec and res.status == "not_found":
        out["note"] = "Not found in the GST registry."
    return out


@router.get("/udyam-lookup/{udyam_no}", response_model=UdyamLookupOut)
def udyam_lookup(udyam_no: str) -> dict:
    value, rec, _ = registry.resolve_udyam(udyam_no)
    value = value or udyam_no.strip().upper()
    out: dict = {
        "found": rec is not None,
        "udyam_masked": mask_udyam(value),
        "format_valid": validators.udyam_format_valid(value),
        "state_from_code": validators.udyam_state(value),
    }
    if rec:
        out.update({k: rec.get(k) for k in ("enterprise_name", "enterprise_type", "major_activity",
                                            "nic_description", "city", "state", "date_of_registration")})
    return out


@router.get("/udyam-search")
def udyam_search(name: str = Query(..., min_length=2), city: str | None = None, state: str | None = None) -> dict:
    """Name (+city) registry search used to auto-fill a missing Udyam number (masked)."""
    hits = registry.search_udyam(name, city, state)
    return {"results": [{"udyam_masked": mask_udyam(h["udyam_number"]), "enterprise_name": h["enterprise_name"],
                         "city": h["city"], "state": h["state"], "score": h["score"]} for h in hits]}


@router.get("/specimens")
def list_specimens() -> dict:
    return {"specimens": service.list_specimens()}


@router.post("/specimens/{applicant_id}/run", response_model=KycApplicationOut)
async def run_specimen(applicant_id: str, body: SpecimenRunIn | None = None, db: Session = Depends(get_db)) -> dict:
    body = body or SpecimenRunIn()
    try:
        app = await run_in_threadpool(service.run_specimen, db, applicant_id, body.journey_id, body.quote_id,
                                      body.language)
    except service.KycError as exc:
        _raise(exc)
    return service.application_view(db, app)


@router.get("/benchmark")
async def benchmark(ids: str | None = Query(None, description="Comma-separated subset, e.g. K01,K12")) -> dict:
    sel = [i.strip().upper() for i in ids.split(",") if i.strip()] if ids else None
    return await run_in_threadpool(service.benchmark, sel)
