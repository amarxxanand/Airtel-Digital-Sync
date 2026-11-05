"""API smoke tests: consent gating, upload/verify, masking, withdrawal erasure, lookups."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

API = "/api/v1/kyc"
DOCS = Path(__file__).resolve().parents[2] / "data" / "kyc_documents"
LANGS = ["en", "hi", "mr", "gu", "ta", "te", "kn", "bn", "pa", "ml"]


def _consent(version=None):
    from app.core.config import get_settings

    return {"accepted": True, "notice_version": version or get_settings().consent_notice_version,
            "purposes": ["telecom_kyc", "registry_verification"]}


def _create(client, **kw):
    r = client.post(f"{API}/applications", json={"language": "en", "consent": _consent(), **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _upload(client, app_id, doc_type, path=None, data=None, name="doc.png", mime="image/png"):
    content = data if data is not None else Path(path).read_bytes()
    return client.post(f"{API}/applications/{app_id}/documents", data={"doc_type": doc_type},
                       files={"file": (name, content, mime)})


@pytest.mark.parametrize("lang", LANGS)
def test_consent_notice_all_languages(client, lang):
    r = client.get(f"{API}/consent/notice", params={"lang": lang})
    assert r.status_code == 200
    n = r.json()
    assert n["language"] == lang and n["version"] and n["marketing_use"] is False
    assert n["retention_days"] == 30 and "30" in n["retention"]
    assert len(n["rights"]) == 4 and len(n["data_collected"]) == 4
    assert "grievance@" in n["grievance"]
    if lang != "en":
        en = client.get(f"{API}/consent/notice", params={"lang": "en"}).json()
        assert n["purpose"] != en["purpose"]


def test_consent_required_403(client):
    body = {"language": "en", "consent": {**_consent(), "accepted": False}}
    assert client.post(f"{API}/applications", json=body).status_code == 403
    body = {"language": "en", "consent": {**_consent(), "purposes": ["telecom_kyc"]}}
    assert client.post(f"{API}/applications", json=body).status_code == 403
    body = {"language": "en", "consent": _consent("1999-01-01.v0")}
    assert client.post(f"{API}/applications", json=body).status_code == 403


def test_upload_and_verify_require_active_consent(client):
    app = _create(client)
    client.post(f"{API}/applications/{app['application_id']}/withdraw-consent")
    r = _upload(client, app["application_id"], "gst_certificate", DOCS / "K12_gst_certificate.png")
    assert r.status_code == 403
    assert client.post(f"{API}/applications/{app['application_id']}/verify").status_code == 403


def test_upload_validation(client):
    app = _create(client)
    aid = app["application_id"]
    assert _upload(client, aid, "gst_certificate", data=b"hello world", name="x.txt", mime="text/plain"
                   ).status_code == 415
    big = b"\x89PNG\r\n\x1a\n" + b"0" * (10 * 1024 * 1024 + 10)
    assert _upload(client, aid, "gst_certificate", data=big).status_code == 413
    assert _upload(client, aid, "passport", DOCS / "K12_gst_certificate.png").status_code == 422
    assert client.post(f"{API}/applications/{aid}/verify").status_code == 409
    assert client.get(f"{API}/applications/KYC-NOPE").status_code == 404


def test_full_flow_k12_approved_masked_and_journey(client, db):
    from app.core.events import create_journey, get_journey
    from app.kyc.service import get_application_summary

    j = create_journey(db)
    app = _create(client, journey_id=j.id, quote_id="Q-TEST")
    aid = app["application_id"]
    assert aid.startswith("KYC-") and app["consent"]["active"]
    for dt in ("gst_certificate", "udyam_certificate", "signatory_id", "address_proof"):
        r = _upload(client, aid, dt, DOCS / f"K12_{dt}.png")
        assert r.status_code == 201, r.text
        assert r.json()["detected_type"] == dt
    r = client.post(f"{API}/applications/{aid}/verify")
    assert r.status_code == 200
    body = r.json()
    assert body["decision"] == "APPROVED"
    text = r.text
    for raw in ("37NBLXS1145E1ZU", "UDYAM-AP-00-5186772", "SYN-ID-365512", "6982457282"):
        assert raw not in text, f"{raw} leaked unmasked"
    assert "37NBL******E1ZU" in text
    assert body["report"]["verified"]["gstin_masked"] == "37NBL******E1ZU"
    assert {c["status"] for c in body["report"]["checks"]} <= {"pass", "warn", "info", "skipped"}
    assert all(not d["retained_for_review"] for d in body["documents"])  # approved: nothing kept

    db.expire_all()
    s = get_application_summary(db, aid)
    assert s.decision == "APPROVED" and s.business_name == "Star Electronics"
    assert s.gstin_masked == "37NBL******E1ZU" and s.pin_code == "762071" and s.city == "Visakhapatnam"
    assert s.signatory_name == "Pooja Agarwal" and s.constitution == "Proprietorship"
    jj = get_journey(db, j.id)
    assert jj.kyc_application_id == aid and jj.current_stage == "kyc_verified"
    assert get_application_summary(db, "KYC-UNKNOWN") is None


def test_wrong_slot_needs_reupload(client):
    app = _create(client)
    aid = app["application_id"]
    r = _upload(client, aid, "address_proof", DOCS / "K12_signatory_id.png")
    assert r.json()["detected_type"] == "signatory_id"
    body = client.post(f"{API}/applications/{aid}/verify").json()
    assert body["decision"] == "NEEDS_REUPLOAD"
    assert "WRONG_DOC_TYPE" in {a["code"] for a in body["report"]["anomalies"]}


def test_manual_review_keeps_encrypted_copy_then_withdraw_erases(client, db):
    from app.core.db import utcnow
    from app.core.events import create_journey, get_journey
    from app.kyc.models import AuditLog, KycDocument
    from app.kyc.service import get_application_summary, load_retained_document, purge_expired

    j = create_journey(db)
    r = client.post(f"{API}/specimens/K08/run", json={"journey_id": j.id})
    assert r.status_code == 200, r.text
    body = r.json()
    aid = body["application_id"]
    assert body["decision"] == "MANUAL_REVIEW"
    assert all(d["retained_for_review"] for d in body["documents"])
    db.expire_all()
    docs = db.query(KycDocument).filter_by(application_id=aid).all()
    blob = Path(docs[0].stored_blob_path)
    assert blob.exists() and not blob.read_bytes().startswith(b"\x89PNG")  # encrypted at rest
    assert load_retained_document(db, aid, "gst_certificate").startswith(b"\x89PNG")
    jj = get_journey(db, j.id)
    assert jj.current_stage == "kyc_failed" and "not authorised" in jj.stage_detail

    # retention purge
    assert purge_expired(db, now=utcnow() + timedelta(days=31)) == len(docs)
    assert not blob.exists()

    # withdrawal erases documents + extracted data, keeps an audit trail
    r = client.post(f"{API}/applications/{aid}/withdraw-consent")
    assert r.status_code == 200
    w = r.json()
    assert w["status"] == "withdrawn" and w["documents"] == [] and w["report"] is None
    assert w["consent"]["active"] is False
    db.expire_all()
    assert db.query(KycDocument).filter_by(application_id=aid).count() == 0
    actions = {a.action for a in db.query(AuditLog).filter_by(application_id=aid)}
    assert {"consent_given", "verified", "consent_withdrawn"} <= actions
    assert get_application_summary(db, aid).decision == "PENDING"


def test_gstin_lookup(client):
    r = client.get(f"{API}/gstin-lookup/37NBLXS1145E1ZU").json()
    assert r["found"] and r["status"] == "Active" and r["checksum_valid"]
    assert r["gstin_masked"] == "37NBL******E1ZU" and "37NBLXS1145E1ZU" not in str(r)
    k06 = client.get(f"{API}/gstin-lookup/08YKZXS8189L1ZO").json()
    assert not k06["found"] and not k06["checksum_valid"]
    assert k06["suggestion"]["changes"] == [{"position": 8, "from": "8", "to": "5"}]
    k01 = client.get(f"{API}/gstin-lookup/37IHKXV5167L1ZS").json()
    assert k01["status"] == "Cancelled"


def test_udyam_lookup(client):
    r = client.get(f"{API}/udyam-lookup/UDYAM-AP-00-5186772").json()
    assert r["found"] and r["city"] == "Visakhapatnam" and r["udyam_masked"] == "UDYAM-AP-**-***6772"
    bad = client.get(f"{API}/udyam-lookup/UDYAM-XX-1").json()
    assert not bad["found"] and not bad["format_valid"]


def test_specimens_and_benchmark_endpoint(client):
    s = client.get(f"{API}/specimens").json()["specimens"]
    assert len(s) == 12
    k05 = next(x for x in s if x["applicant_id"] == "K05")
    assert k05["missing_documents"] == ["udyam_certificate"]
    b = client.get(f"{API}/benchmark", params={"ids": "K12,K03"}).json()
    assert b["total"] == 2 and b["passed"] == 2
    assert client.post(f"{API}/specimens/K99/run").status_code == 404


def test_pdf_upload_first_page(client):
    import pymupdf as fitz

    img = (DOCS / "K12_address_proof.png").read_bytes()
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)  # A4 points; image rendered back at 200 dpi
    page.insert_image(page.rect, stream=img)
    pdf = doc.tobytes()
    app = _create(client)
    r = _upload(client, app["application_id"], "address_proof", data=pdf, name="bill.pdf", mime="application/pdf")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["mime"] == "application/pdf" and body["detected_type"] == "address_proof"
    assert body["fields"]["bill_date"] == "2026-07-06"
    assert body["fields"]["consumer_number"] == "******7282"
