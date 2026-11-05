"""Localized backend text: quote line reasons, advisor recommendation surface, tracker."""

from __future__ import annotations

import json
from pathlib import Path

from tests.test_orders_flow import ADMIN, PHONE, env, _new_quote_id  # noqa: F401  (fixture reuse)

I18N = Path(__file__).resolve().parents[1] / "app" / "advisor" / "i18n"
PROFILE = {"business_name": "Sharma Kirana", "business_type": "Kirana store", "city": "Lucknow",
           "employee_count": 2, "num_sites": 1, "has_gstin": True}
NEW_KEYS = ["seg.label.micro", "issue.REQUIRES_GSTIN", "issue.CITY_TIER", "issue.REQUIRES_BASE", "nudge.gst",
            "nudge.udyam", "assumptions", "proceed_noquote", "chip.add_wifi"]


def test_quote_reasons_localized_with_english_fallback(client):
    body = {"profile": PROFILE, "lines": [{"product_id": "P01"}]}
    en = client.post("/api/v1/quotes/preview", json=body).json()["lines"][0]
    hi = client.post("/api/v1/quotes/preview", json=body | {"language": "hi"}).json()["lines"][0]
    assert en["reason_key"] == "reason.base_fibre_100" and en["reason"].startswith("Fast, unlimited")
    assert hi["reason"] != en["reason"] and any("ऀ" <= c <= "ॿ" for c in hi["reason"])
    q = client.post("/api/v1/quotes", json=body | {"language": "ta"}).json()
    got = client.get(f"/api/v1/quotes/{q['quote_id']}", params={"lang": "te"}).json()["lines"][0]["reason"]
    shared = client.get(f"/api/v1/quotes/shared/{q['share_token']}", params={"lang": "kn"}).json()["lines"][0]["reason"]
    assert got != shared and got != en["reason"]
    assert client.get(f"/api/v1/quotes/{q['quote_id']}", params={"lang": "xx"}).json()["lines"][0]["reason"] == en["reason"]


def test_all_languages_have_new_advisor_keys():
    for f in I18N.glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        assert all(k in d for k in NEW_KEYS), f.name


def test_advisor_recommendation_surface_localized(client):
    sid = client.post("/api/v1/advisor/sessions", json={"language": "hi"}).json()["session_id"]
    turn = client.post(f"/api/v1/advisor/sessions/{sid}/messages", json={
        "text": "I run a kirana store in Lucknow with 2 staff, no GST, want WhatsApp orders and UPI"}).json()
    rec = turn["recommendation"]
    if rec is None:  # still asking questions: force it
        rec = client.patch(f"/api/v1/advisor/sessions/{sid}/profile", json={"recommend_now": True}).json()["recommendation"]
    assert rec["segment_label"] != "Micro retail & services"
    assert all(any("ऀ" <= c <= "ॿ" for c in b["message"]) for b in rec["blocked"])
    assert all(any("ऀ" <= c <= "ॿ" for c in n) for n in rec["nudges"])


def test_tracker_rerenders_in_requested_language(env, client):  # noqa: F811
    from app.core.clock import business_today
    from app.orders import service

    db, j, state, calls = env
    _new_quote_id(state, "LOC")
    s = service.create_order(db, quote_id="Q-TLOC", kyc_application_id="K-1", contact_phone=PHONE)
    t = f"/api/v1/orders/track/{s.tracking_token}"
    en = client.get(t).json()
    hi = client.get(t, params={"lang": "hi"}).json()
    assert en["milestones"][0]["title"] == "Order placed & bundle confirmed"
    assert hi["milestones"][0]["title"] != en["milestones"][0]["title"]
    assert hi["notifications"][0]["message"] != en["notifications"][0]["message"] and s.order_id in hi["notifications"][0]["message"]
    assert client.get(t, params={"lang": "zz"}).json()["milestones"][0]["title"] == en["milestones"][0]["title"]
    for n in en["notifications"]:
        assert n["created_at"].startswith(business_today().isoformat()) and n["created_at"].endswith(("Z", "+00:00"))
    assert en["milestones"][0]["completed_at"].startswith(business_today().isoformat())
