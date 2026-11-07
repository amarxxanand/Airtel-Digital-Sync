"""Partner: attribution, commissions, dashboard, referral QR, triage."""

from __future__ import annotations

import pytest

from app.core.events import create_journey, track_event, update_journey
from app.partner import service, triage
from app.partner.demo_seed import seed_demo_journeys
from app.partner.startup import seed_partners


@pytest.fixture(autouse=True, scope="module")
def _seed(app):
    from app.core.db import get_sessionmaker, init_db

    init_db()
    seed_partners()
    s = get_sessionmaker()()
    seed_demo_journeys(s)
    s.close()


def test_partners_seeded_idempotent():
    assert seed_partners() == 0
    p = service.resolve_partner("cp-pune-014")
    assert p and p["code"] == "CP-PUNE-014" and p["city"] == "Pune"
    assert service.resolve_partner("NOPE") is None and service.resolve_partner(None) is None


def test_attribution_idempotent_and_commission(db):
    j = create_journey(db, channel="assisted", partner_code="CP-INDORE-007")
    for _ in range(3):
        service.record_attribution(db, partner_code="CP-INDORE-007", event="activation", journey_id=j.id, ref_id="ORD-T1", value_inr=5000)
    service.record_attribution(db, partner_code="CP-INDORE-007", event="order", journey_id=j.id, ref_id="ORD-T1", value_inr=5000)
    db.commit()
    c = service.commissions(db, "CP-INDORE-007")
    acts = [e for e in c["events"] if e["event"] == "activation" and e["ref_id"] == "ORD-T1"]
    assert len(acts) == 1 and acts[0]["commission_inr"] == 5000  # 100% x rate factor 100
    orders = [e for e in c["events"] if e["event"] == "order" and e["ref_id"] == "ORD-T1"]
    assert len(orders) == 1 and orders[0]["commission_inr"] == 0
    # retention-linked: half on activation, half held until the customer has stayed 6 months
    assert acts[0]["upfront_inr"] == 2500 and acts[0]["retention_inr"] == 2500 and acts[0]["retention_status"] == "held"
    assert c["earned_inr"] >= 2500 and c["retention_held_inr"] >= 2500


def test_retention_share_released_after_six_months_or_forfeited_on_cancel(db):
    from datetime import date, datetime, timedelta, timezone

    from app.orders.models import Order

    j = create_journey(db, partner_code="CP-PUNE-014")
    service.record_attribution(db, partner_code="CP-PUNE-014", event="activation", journey_id=j.id, ref_id="ORD-RET-OK", value_inr=4000)
    db.add(Order(id="ORD-RET-X", quote_id="Q-X", kyc_application_id="K-X", status="cancelled",
                 placed_on=date(2026, 7, 1), eta_date=date(2026, 7, 8)))
    service.record_attribution(db, partner_code="CP-PUNE-014", event="activation", journey_id=j.id, ref_id="ORD-RET-X", value_inr=2000)
    db.commit()
    later = datetime.now(timezone.utc) + timedelta(days=service.RETENTION_DAYS + 1)
    now_c, later_c = service.commissions(db, "CP-PUNE-014"), service.commissions(db, "CP-PUNE-014", now=later)
    ev = {e["ref_id"]: e for e in later_c["events"] if e["event"] == "activation"}
    assert ev["ORD-RET-OK"]["retention_status"] == "released" and ev["ORD-RET-X"]["retention_status"] == "forfeited"
    assert later_c["earned_inr"] - now_c["earned_inr"] >= 2000  # ORD-RET-OK's held half is now paid
    assert later_c["retention_forfeited_inr"] >= 1000 and "6 months" in later_c["rule"]
    assert service.dashboard(db, "CP-PUNE-014")["kpis"]["commission_retention_held_inr"] >= 2000


def test_field_rep_rate_factor_and_journey_value_fallback(db):
    j = create_journey(db, channel="assisted", partner_code="FS-REP-221")
    update_journey(db, j.id, monthly_value_inr=10000)
    service.record_attribution(db, partner_code="FS-REP-221", event="activation", journey_id=j.id, value_inr=0)
    db.commit()
    ev = [e for e in service.commissions(db, "FS-REP-221")["events"] if e["journey_id"] == j.id]
    assert ev and ev[0]["commission_inr"] == 6000  # rate factor 60%


def test_attribution_never_raises(db):
    service.record_attribution(db, partner_code=None, event="lead", journey_id="x")
    service.record_attribution(db, partner_code="UNKNOWN-1", event="activation", journey_id="x", ref_id="r")
    service.record_attribution(db, partner_code="CP-PUNE-014", event="bogus", journey_id="x", ref_id="r")  # type: ignore[arg-type]
    service.record_attribution(db, partner_code="CP-PUNE-014", event="lead")
    db.commit()


def test_pending_commission(db):
    j = create_journey(db, partner_code="CP-KOCHI-009")
    service.record_attribution(db, partner_code="CP-KOCHI-009", event="order", journey_id=j.id, ref_id="O-PEND", value_inr=2000)
    db.commit()
    c = service.commissions(db, "CP-KOCHI-009")
    assert c["pending_inr"] == 2100  # 105% rate factor


def test_dashboard_digital_vs_historical(db):
    d = service.dashboard(db, "CP-PUNE-014")
    k = d["kpis"]
    assert k["digital_journeys"] >= 3 and k["activations"] >= 1 and k["quotes"] >= 2
    assert [r["stage"] for r in d["digital_funnel"]][0] == "Lead"
    assert [r["count"] for r in d["historical_funnel"]] == [5000, 3406, 1974, 861, 588, 368]
    assert d["territory"] == "Pune" and d["territory_funnel"][0]["count"] == 265
    assert service.dashboard(db, None)["scope"] == "all"


def test_referral_qr_svg(db):
    r = service.referral_link(db, "CP-PUNE-014")
    assert r["url"].endswith("/?ref=CP-PUNE-014")
    assert r["qr_svg"].lstrip().startswith("<svg") and "<path" in r["qr_svg"]
    assert service.referral_link(db, "NOPE") is None


def test_triage_historical_ranked_and_filtered(db):
    q = triage.triage_queue(db, source="historical", limit=10)
    evs = [i["expected_value_inr"] for i in q["items"]]
    assert evs == sorted(evs, reverse=True) and q["total"] > 4000
    it = q["items"][0]
    for k in ("id", "business_name", "segment", "city", "propensity", "risk_tier", "recommended_action", "expected_value_inr", "contact", "actions", "drop_point"):
        assert k in it
    assert it["actions"]["whatsapp"]["url"].startswith("https://wa.me/?text=")
    assert "assisted=1" in it["actions"]["assist"]["url"]
    assert "*" in (it["contact"]["name"] or "*") or "." in it["contact"]["name"]
    pune = triage.triage_queue(db, partner_code="CP-PUNE-014", source="historical", limit=200)
    assert pune["total"] > 0 and {i["city"] for i in pune["items"]} == {"Pune"}
    micro = triage.triage_queue(db, segment="micro", source="historical", tier=2, limit=50)
    assert micro["items"] and all(i["segment"] == "Micro retail & services" and i["city_tier"] == 2 for i in micro["items"])
    hr = triage.triage_queue(db, risk_tier="High Propensity", source="historical", limit=5)
    assert all(i["risk_tier"] == "High Propensity" for i in hr["items"])
    page2 = triage.triage_queue(db, source="historical", limit=10, offset=10)
    assert page2["items"][0]["id"] != q["items"][0]["id"]


def test_triage_live_stalled_journey(db):
    q = triage.triage_queue(db, source="live", limit=20)
    ids = {i["journey_id"] for i in q["items"]}
    assert "J-DEMO-KYC" in ids and "J-DEMO-QUOTE" in ids and "J-DEMO-NEEDS" in ids
    assert "J-DEMO-FRESH" not in ids and "J-DEMO-ACTIVE" not in ids  # idle < 10 min / already activated
    kyc = next(i for i in q["items"] if i["journey_id"] == "J-DEMO-KYC")
    assert kyc["drop_point"] == "KYC: Electricity bill older than 90 days"
    assert "Smart KYC" in kyc["recommended_action"]
    assert "journey=J-DEMO-KYC" in kyc["actions"]["assist"]["url"] and "ref=CP-PUNE-014" in kyc["actions"]["assist"]["url"]
    assert kyc["contact"]["phone_masked"] and "*" in kyc["contact"]["phone_masked"]
    needs = next(i for i in q["items"] if i["journey_id"] == "J-DEMO-NEEDS")
    assert needs["propensity"] > 0 and needs["expected_value_inr"] > 0
    mixed = triage.triage_queue(db, source="all", limit=200)
    assert mixed["summary"]["live"] >= 3 and mixed["summary"]["historical"] > 4000
    evs = [i["expected_value_inr"] for i in mixed["items"]]
    assert evs == sorted(evs, reverse=True)
    pq = triage.triage_queue(db, partner_code="CP-PUNE-014", source="live")
    assert {i["journey_id"] for i in pq["items"]} == {"J-DEMO-KYC"}


def test_triage_action_hides_won_and_logs(client):
    first = client.get("/api/v1/partner/triage", params={"source": "historical", "limit": 1}).json()["items"][0]
    r = client.post(f"/api/v1/partner/triage/{first['id']}/action", json={"action": "whatsapp", "partner_code": "CP-PUNE-014", "note": "sent"})
    assert r.status_code == 200 and r.json()["next"]["url"].startswith("https://wa.me/")
    again = client.get("/api/v1/partner/triage", params={"source": "historical", "limit": 1}).json()["items"][0]
    assert again["id"] == first["id"] and again["last_action"]["action"] == "whatsapp"
    assert client.post(f"/api/v1/partner/triage/{first['id']}/action", json={"action": "won"}).status_code == 200
    nxt = client.get("/api/v1/partner/triage", params={"source": "historical", "limit": 1}).json()["items"][0]
    assert nxt["id"] != first["id"]
    assert client.post("/api/v1/partner/triage/hist:NOPE/action", json={"action": "won"}).status_code == 404
    assert client.post(f"/api/v1/partner/triage/{nxt['id']}/action", json={"action": "dance"}).status_code == 422


def test_http_partner_endpoints(client):
    assert len(client.get("/api/v1/partner/partners").json()["partners"]) >= 8
    assert client.get("/api/v1/partner/partners/CP-PUNE-014").json()["city"] == "Pune"
    assert client.get("/api/v1/partner/partners/ZZZ").status_code == 404
    d = client.get("/api/v1/partner/dashboard", params={"partner_code": "CP-PUNE-014"}).json()
    assert d["kpis"]["digital_journeys"] >= 3
    assert client.get("/api/v1/partner/dashboard", params={"partner_code": "ZZZ"}).status_code == 404
    assert client.get("/api/v1/partner/funnel").json()["historical_funnel"][0]["count"] == 5000
    assert "earned_inr" in client.get("/api/v1/partner/commissions", params={"partner_code": "CP-PUNE-014"}).json()
    assert "<svg" in client.get("/api/v1/partner/referral-link", params={"partner_code": "CP-PUNE-014"}).json()["qr_svg"]
    assert client.post("/api/v1/partner/demo/seed").status_code == 403
    assert client.post("/api/v1/partner/demo/seed", headers={"x-admin-token": "demo-admin-token"}).json()["created"] == 0
