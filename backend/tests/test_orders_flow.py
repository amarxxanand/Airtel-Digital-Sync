"""Orders: SLA math, create/advance/reschedule/track, admin auth, masking."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.clock import business_today
from app.core.events import create_journey, get_journey
from app.orders import sla
from app.schemas.commerce import QuoteLineOut, QuoteOut
from app.schemas.common import BusinessProfile
from app.schemas.kyc import KycSummary

ADMIN = {"X-Admin-Token": "demo-admin-token"}
PHONE = "9876543210"


# ---------------------------------------------------------------- SLA math
@pytest.mark.parametrize("span", [1, 3, 5, 14, 21, 30])
def test_sla_math(span):
    d0 = date(2026, 7, 15)
    plan = sla.build_plan(d0, [1, span])
    t = plan.targets
    assert plan.eta == d0 + timedelta(days=span) == t["activated"]
    assert t["placed"] == t["kyc_verified"] == d0
    assert t["feasibility"] == d0 + timedelta(days=1 if span > 1 else 0)
    assert t["feasibility"] <= t["dispatch"] <= t["installation"] <= t["activated"]
    assert t["installation"] == max(plan.eta - timedelta(days=1), t["dispatch"])
    if span >= 5:
        assert abs((t["dispatch"] - d0).days - 0.4 * span) <= 0.5


def test_sla_slots_skip_sundays():
    opts = sla.slot_options(date(2026, 7, 18))  # Saturday
    days = sorted({d for d, _ in opts})
    assert len(days) == 6 and len(opts) == 18
    assert all(d.weekday() != 6 for d in days)
    assert sla.parse_slot_id(sla.slot_id(date(2026, 7, 20), "12:00-15:00")) == (date(2026, 7, 20), "12:00-15:00")


# ---------------------------------------------------------------- fixtures
def _quote(journey_id, status="accepted", install=(3, 14), partner="PRT-1", valid=True):
    lines = [
        QuoteLineOut(product_id=f"P{i}", product_name=f"Product {i}", category="Connectivity", unit="line", quantity=1,
                     unit_price_inr=1000, monthly_inr=1000, one_time_inr=500, min_contract_months=12, install_days=d)
        for i, d in enumerate(install)
    ]
    return QuoteOut(
        quote_id="Q-TEST0001", journey_id=journey_id, share_token="s", status=status, profile=BusinessProfile(city="Pune"),
        lines=lines, contract_months=12, min_contract_months_required=12, monthly_subtotal_inr=2000, discount_pct=0,
        discount_inr=0, monthly_after_discount_inr=2000, monthly_gst_inr=360, monthly_total_inr=2360,
        one_time_subtotal_inr=1000, one_time_gst_inr=180, one_time_total_inr=1180, first_bill_inr=3540,
        total_contract_value_inr=28320, install_eta_days=max(install), valid=valid, partner_code=partner,
        created_at="2026-07-15T00:00:00Z", valid_until="2026-07-30",
    )


@pytest.fixture
def env(db, monkeypatch):
    from app.kyc import service as kyc_s
    from app.partner import service as partner_s
    from app.quote import service as quote_s

    j = create_journey(db)
    calls: dict = {"attr": [], "ordered": [], "accepted": []}
    state = {"q": _quote(j.id), "decision": "APPROVED"}

    monkeypatch.setattr(quote_s, "get_quote", lambda db, qid: state["q"])

    def accept(db, qid):
        calls["accepted"].append(qid)
        state["q"] = state["q"].model_copy(update={"status": "accepted"})
        return state["q"]

    monkeypatch.setattr(quote_s, "accept_quote", accept)
    monkeypatch.setattr(quote_s, "mark_quote_ordered", lambda db, qid: calls["ordered"].append(qid))
    monkeypatch.setattr(
        kyc_s, "get_application_summary",
        lambda db, aid: KycSummary(
            application_id=aid, journey_id=j.id, decision=state["decision"], business_name="Sharma Pharmacy",
            gstin_masked="27ABCDE****Z5", installation_address="12 MG Road, Pune", pin_code="411001", city="Pune", state="MH",
        ),
    )
    monkeypatch.setattr(partner_s, "record_attribution", lambda db, **kw: calls["attr"].append(kw))
    return db, j, state, calls


def _new_quote_id(state, suffix):
    state["q"] = state["q"].model_copy(update={"quote_id": f"Q-T{suffix}"})


# ------------------------------------------------------------------- tests
def test_create_order_happy_path(env):
    from app.orders import service

    db, j, state, calls = env
    state["q"] = state["q"].model_copy(update={"status": "draft", "quote_id": "Q-HAPPY"})
    s = service.create_order(db, quote_id="Q-HAPPY", kyc_application_id="K-1", contact_phone=PHONE)
    assert s.order_id.startswith("ORD-") and s.status == "kyc_verified"
    assert s.eta_date == business_today() + timedelta(days=14)
    assert s.tracking_url.endswith(f"/track/?t={s.tracking_token}")
    assert calls["accepted"] == ["Q-HAPPY"] and calls["ordered"] == ["Q-HAPPY"]
    assert calls["attr"][0]["event"] == "order" and calls["attr"][0]["value_inr"] == 2360
    jj = get_journey(db, j.id)
    assert jj.current_stage == "order_placed" and jj.order_id == s.order_id and jj.contact_phone == PHONE
    # idempotent
    assert service.create_order(db, quote_id="Q-HAPPY", kyc_application_id="K-1").order_id == s.order_id
    t = service.get_tracker(db, s.tracking_token)
    assert [m.status for m in t.milestones] == ["done", "done", "current", "upcoming", "upcoming", "upcoming"]
    assert len(t.notifications) == 4 and {n.channel for n in t.notifications} == {"sms", "whatsapp"}
    assert t.install_slot.window == "09:00-12:00" and t.install_slot.date.weekday() != 6
    assert t.engineer.badge_id.startswith("ACC-ENG-") and len(t.lines) == 2


def test_engineer_deterministic():
    from app.orders.service import make_engineer

    assert make_engineer("Pune") == make_engineer("pune")


def test_409_when_kyc_not_approved(env):
    from fastapi import HTTPException

    from app.orders import service

    db, j, state, calls = env
    _new_quote_id(state, "KYC")
    state["decision"] = "MANUAL_REVIEW"
    with pytest.raises(HTTPException) as e:
        service.create_order(db, quote_id="Q-TKYC", kyc_application_id="K-2")
    assert e.value.status_code == 409 and "APPROVED" in e.value.detail
    assert not calls["ordered"]


def test_409_quote_invalid_draft(env):
    from fastapi import HTTPException

    from app.orders import service

    db, j, state, calls = env
    state["q"] = state["q"].model_copy(update={"status": "draft", "valid": False, "quote_id": "Q-BAD"})
    with pytest.raises(HTTPException) as e:
        service.create_order(db, quote_id="Q-BAD", kyc_application_id="K-3")
    assert e.value.status_code == 409


def test_advance_to_activated_and_reschedule(env, client):
    db, j, state, calls = env
    _new_quote_id(state, "ADV")
    r = client.post("/api/v1/orders", json={"quote_id": "Q-TADV", "kyc_application_id": "K-4", "contact_phone": PHONE})
    assert r.status_code == 200, r.text
    s = r.json()
    tok, oid = s["tracking_token"], s["order_id"]

    # reschedule to a later slot pushes installation + activation
    slots = client.get(f"/api/v1/orders/track/{tok}/slots").json()
    assert len(slots["slots"]) == 18
    last = slots["slots"][-1]
    before = client.get(f"/api/v1/orders/track/{tok}").json()
    rr = client.post(f"/api/v1/orders/track/{tok}/reschedule", json={"slot_id": last["slot_id"]})
    assert rr.status_code == 200
    after = rr.json()
    assert after["install_slot"]["slot_id"] == last["slot_id"]
    assert after["eta_date"] >= before["eta_date"]
    inst = next(m for m in after["milestones"] if m["key"] == "installation")
    act = next(m for m in after["milestones"] if m["key"] == "activated")
    assert inst["target_date"] >= last["date"] and act["target_date"] > inst["target_date"]
    assert after["notifications"][0]["template"].startswith(("install_rescheduled", "DLT_rescheduled"))
    assert client.post(f"/api/v1/orders/track/{tok}/reschedule", json={"slot_id": "2020-01-01_0900"}).status_code == 409
    assert client.post(f"/api/v1/orders/track/{tok}/reschedule", json={"slot_id": "junk"}).status_code == 422

    # admin auth
    assert client.post(f"/api/v1/orders/{oid}/advance").status_code == 401
    assert client.post(f"/api/v1/orders/{oid}/advance", headers={"X-Admin-Token": "bad"}).status_code == 401
    assert client.get(f"/api/v1/orders/{oid}/notifications").status_code == 401

    n_before = len(client.get(f"/api/v1/orders/{oid}/notifications", headers=ADMIN).json())
    for _ in range(3):
        assert client.post(f"/api/v1/orders/{oid}/advance", headers=ADMIN).status_code == 200
    mid = client.get(f"/api/v1/orders/track/{tok}").json()
    assert mid["status"] == "installation" and mid["milestones"][5]["status"] == "current"
    assert mid["can_reschedule"] is False
    done = client.post(f"/api/v1/orders/{oid}/advance", headers=ADMIN).json()
    assert done["status"] == "activated" and done["progress_pct"] == 100 and done["days_remaining"] == 0
    assert all(m["status"] == "done" for m in done["milestones"])
    assert client.post(f"/api/v1/orders/{oid}/advance", headers=ADMIN).status_code == 409
    adm = client.get(f"/api/v1/orders/{oid}/notifications", headers=ADMIN).json()
    assert len(adm) == n_before + 4 * 2 and adm[0]["payload"]
    db.expire_all()
    jj = get_journey(db, j.id)
    assert jj.current_stage == "activated" and jj.status == "completed"
    assert [c["event"] for c in calls["attr"]] == ["order", "activation"]


def test_tracking_by_token_and_masking(env, client):
    from app.orders import service

    db, j, state, calls = env
    _new_quote_id(state, "MASK")
    s = service.create_order(db, quote_id="Q-TMASK", kyc_application_id="K-5", contact_phone=PHONE)
    assert service.get_order_summary_by_token(db, s.tracking_token).order_id == s.order_id
    assert service.get_order_summary_by_token(db, "nope") is None
    assert client.get("/api/v1/orders/track/nope").status_code == 404
    r = client.get(f"/api/v1/orders/track/{s.tracking_token}")
    body = r.text
    assert PHONE not in body and r.json()["contact_phone_masked"] == "98******10"
    assert "No need to call" in r.json()["support_note"]
    assert all(n["to_masked"] == "98******10" for n in r.json()["notifications"])
    adm = client.get(f"/api/v1/orders/{s.order_id}/notifications", headers=ADMIN).text
    assert PHONE not in adm
    assert r.json()["notifications"][0]["created_at"] >= r.json()["notifications"][-1]["created_at"]


def test_attribution_failure_does_not_break_order(env, monkeypatch):
    from app.orders import service
    from app.partner import service as partner_s

    db, j, state, calls = env
    _new_quote_id(state, "ATTR")
    monkeypatch.setattr(partner_s, "record_attribution", lambda db, **kw: 1 / 0)
    s = service.create_order(db, quote_id="Q-TATTR", kyc_application_id="K-6")
    assert s.order_id
