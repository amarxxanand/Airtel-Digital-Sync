"""Quote API end-to-end: preview, create, get, patch, accept, shared link, PDF, journey events."""

from __future__ import annotations

from app.core.events import create_journey, get_journey, journey_events

PROFILE = {"business_name": "Sharma Kirana", "business_type": "Kirana store", "city": "Lucknow",
           "employee_count": 2, "num_sites": 1, "has_gstin": True}
LINES = [{"product_id": "P01"}, {"product_id": "P07", "quantity": 2}, {"product_id": "P19"}]


def test_catalogue_endpoints(client):
    assert len(client.get("/api/v1/catalogue/products").json()) == 25
    p = client.get("/api/v1/catalogue/products/p10").json()
    assert p["product_id"] == "P10" and p["rules"]
    assert client.get("/api/v1/catalogue/products/P77").status_code == 404
    cities = client.get("/api/v1/catalogue/cities").json()
    assert {"city": "Lucknow", "tier": 2, "state": "Uttar Pradesh", "in_dataset": True} in cities
    c = client.post("/api/v1/catalogue/classify", json={"business_type": "Dental clinic"}).json()
    assert c["segment"] == "prof" and c["confidence"] == 1.0
    e = client.post("/api/v1/catalogue/eligibility",
                    json={"profile": {"has_gstin": False, "num_sites": 1}, "cart": [{"product_id": "P10"}]}).json()
    assert e["valid"] is False and "Managed SD-WAN requires an active, verified GSTIN." in [i["message"] for i in e["issues"]]
    r = client.post("/api/v1/catalogue/recommend", json={"profile": PROFILE | {"needs": ["upi_pos"]}}).json()
    assert r["segment"] == "micro" and "P19" in [ln["product_id"] for ln in r["lines"]]


def test_quote_lifecycle(client, db):
    j = create_journey(db, partner_code=None)
    jid = j.id

    prev = client.post("/api/v1/quotes/preview", json={"profile": PROFILE, "lines": LINES}).json()
    assert prev["quote_id"] == "PREVIEW" and prev["valid"]

    r = client.post("/api/v1/quotes", json={"journey_id": jid, "profile": PROFILE, "lines": LINES,
                                            "contract_months": 6, "partner_code": "P-TEST"})
    assert r.status_code == 201
    q = r.json()
    assert q["quote_id"].startswith("Q-") and q["status"] == "draft" and q["valid"]
    assert q["contract_months"] == 12 and any(i["code"] == "CONTRACT_TOO_SHORT" for i in q["issues"])
    assert q["valid_until"] == "2026-07-30" and q["share_url"].endswith(q["share_token"])
    assert q["monthly_subtotal_inr"] == 1099 + 2 * 349 + 749  # list prices
    assert q["monthly_after_discount_inr"] == 1049 + 2 * 324 + 674  # 12-month prices
    assert q["profile"]["segment"] == "micro" and q["profile"]["state"] == "Uttar Pradesh"
    qid = q["quote_id"]

    assert client.get(f"/api/v1/quotes/{qid}").json()["monthly_total_inr"] == q["monthly_total_inr"]
    assert client.get(f"/api/v1/quotes/shared/{q['share_token']}").json()["quote_id"] == qid
    assert client.get("/api/v1/quotes/shared/nope").status_code == 404
    assert client.get("/api/v1/quotes/Q-NOPE").status_code == 404

    # toggle: add failover, 24-month plan
    p = client.patch(f"/api/v1/quotes/{qid}", json={"lines": LINES + [{"product_id": "P09"}],
                                                    "contract_months": 24}).json()
    assert p["contract_months"] == 24 and len(p["lines"]) == 4
    assert p["monthly_after_discount_inr"] == 999 + 2 * 299 + 599 + 499  # 24 months = catalogue floor
    assert [o["months"] for o in p["term_options"]] == [12, 24]

    pdf = client.get(f"/api/v1/quotes/{qid}/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")

    a = client.post(f"/api/v1/quotes/{qid}/accept").json()
    assert a["status"] == "accepted"
    assert client.post(f"/api/v1/quotes/{qid}/accept").json()["status"] == "accepted"  # idempotent
    assert client.patch(f"/api/v1/quotes/{qid}", json={"contract_months": 36}).status_code == 409

    db.expire_all()
    jr = get_journey(db, jid)
    assert jr.quote_id == qid and jr.current_stage == "quote_accepted" and jr.segment == "micro"
    assert jr.monthly_value_inr == p["monthly_subtotal_inr"] and jr.business_name == "Sharma Kirana"
    assert {"quote_created", "quote_accepted"} <= {e.event for e in journey_events(db, jid)}


def test_invalid_quote_cannot_be_accepted(client):
    q = client.post("/api/v1/quotes", json={"profile": {"has_gstin": False, "city": "Patna"},
                                            "lines": [{"product_id": "P09"}]}).json()
    assert q["valid"] is False
    msg = [i["message"] for i in q["issues"]]
    assert "Backup Failover requires an active primary broadband or leased line connection." in msg
    assert client.post(f"/api/v1/quotes/{q['quote_id']}/accept").status_code == 409


def test_service_contract_mark_ordered(db):
    from app.quote import service
    from app.schemas.common import BusinessProfile, CartLine

    q = service.create_quote(db, journey_id=None, profile=BusinessProfile(**PROFILE),
                             lines=[CartLine(product_id="P01")])
    assert service.accept_quote(db, q.quote_id).status == "accepted"
    service.mark_quote_ordered(db, q.quote_id)
    db.commit()
    assert service.get_quote(db, q.quote_id).status == "ordered"
    assert service.get_quote(db, "Q-MISSING") is None


def test_quote_expires_after_validity(db, monkeypatch):
    from datetime import date

    from app.quote import service
    from app.schemas.common import BusinessProfile, CartLine

    q = service.create_quote(db, journey_id=None, profile=BusinessProfile(**PROFILE),
                             lines=[CartLine(product_id="P01")])
    monkeypatch.setattr(service, "business_today", lambda: date(2026, 8, 1))
    assert service.get_quote(db, q.quote_id).status == "expired"
    import pytest

    with pytest.raises(service.QuoteStateError):
        service.accept_quote(db, q.quote_id)
