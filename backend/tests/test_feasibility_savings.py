"""Fibre feasibility before the quote (FIXES item 8) and the savings view (item 7)."""

from __future__ import annotations

import random

from app.advisor import nlu
from app.catalogue import feasibility
from app.catalogue.eligibility import check_eligibility
from app.catalogue.recommender import recommend
from app.quote.service import price_cart
from app.schemas.common import BusinessProfile, CartLine

API = "/api/v1/advisor"
NO_FIBRE, FIBRE = "226101", "411001"  # feasibility.DEMO_PINCODES


def _pharmacy(**kw) -> BusinessProfile:
    base = dict(business_type="Pharmacy", city="Lucknow", employee_count=4, num_sites=1, has_gstin=True,
                needs=["upi_pos", "failover"])
    return BusinessProfile(**{**base, **kw})


# --- coverage mock ------------------------------------------------------------------------------
def test_coverage_is_deterministic_and_demo_pincodes_are_fixed():
    assert feasibility.check(NO_FIBRE, 2).fibre_available is False
    assert feasibility.check(FIBRE, 1).fibre_available is True
    assert feasibility.check("560034", 1) == feasibility.check("560034", 1)
    assert feasibility.check(None) is None and feasibility.check("012345") is None and feasibility.check("12345") is None


def test_coverage_is_calibrated_to_the_leads_data():
    """smb_leads.csv: 'Site not feasible for fibre' ended 4.6% of tier-1 and 9.5% of tier-2 post-KYC journeys."""
    rng = random.Random(7)
    pins = [str(rng.randint(110000, 855999)) for _ in range(20000)]
    for tier, rate in ((1, 0.046), (2, 0.095)):
        share = sum(not feasibility.fibre_available(p, tier) for p in pins) / len(pins)
        assert abs(share - rate) < 0.01, (tier, share)


# --- rules engine -------------------------------------------------------------------------------
def test_fibre_products_are_blocked_where_there_is_no_fibre():
    cart = [CartLine(product_id=p) for p in ("P01", "P04", "P05")]
    codes = {(i.product_id, i.code) for i in check_eligibility(_pharmacy(pincode=NO_FIBRE), cart)}
    assert ("P01", "FIBRE_NOT_FEASIBLE") in codes and ("P05", "FIBRE_NOT_FEASIBLE") in codes
    assert not any(pid == "P04" for pid, _ in codes)
    for pin in (FIBRE, None):
        assert not any(i.code == "FIBRE_NOT_FEASIBLE" for i in check_eligibility(_pharmacy(pincode=pin), cart))


def test_recommender_switches_to_airfiber_and_explains_fibre_only_addons():
    rec = recommend(_pharmacy(pincode=NO_FIBRE))
    assert rec.lines[0].product_id == "P04"
    assert not {ln.product_id for ln in rec.lines} & feasibility.FIBRE_PRODUCTS
    assert ("P09", "FIBRE_NOT_FEASIBLE") in {(b.product_id, b.code) for b in rec.blocked}
    assert rec.feasibility.fibre_available is False and rec.feasibility.airfiber_install_days == 2
    with_fibre = recommend(_pharmacy(pincode=FIBRE))
    assert with_fibre.lines[0].product_id == "P01" and "P09" in {ln.product_id for ln in with_fibre.lines}
    assert recommend(_pharmacy()).feasibility is None


def test_quote_cannot_include_fibre_where_there_is_none():
    q = price_cart(_pharmacy(pincode=NO_FIBRE), [CartLine(product_id="P01")], contract_months=12)
    assert not q.valid and any(i.code == "FIBRE_NOT_FEASIBLE" for i in q.issues)


# --- savings view -------------------------------------------------------------------------------
def test_spend_comparison_matches_the_quote_total():
    for spend in (1500, 9000):
        prof = _pharmacy(current_monthly_spend_inr=spend)
        rec = recommend(prof)
        q = price_cart(prof, [CartLine(product_id=ln.product_id, quantity=ln.quantity) for ln in rec.lines],
                       contract_months=rec.contract_months)
        s = rec.spend
        assert s.bundle_monthly_inr == q.monthly_total_inr  # same number on the card, in the text and on the quote
        assert s.delta_inr == s.bundle_monthly_inr - spend and s.yearly_inr == abs(s.delta_inr) * 12
        assert s.services == len(rec.lines)
    assert recommend(_pharmacy()).spend is None


# --- NLU ----------------------------------------------------------------------------------------
def test_pincode_extraction_in_several_languages():
    assert nlu.extract("our shop pincode is 226101")["pincode"] == "226101"
    out = nlu.extract("PIN code: 560 034, budget 2000")
    assert out["pincode"] == "560034" and out["monthly_budget_inr"] == 2000
    assert nlu.extract("दुकान का पिन कोड 226101 है")["pincode"] == "226101"
    assert nlu.extract("கடை பின் கோடு 641001")["pincode"] == "641001"
    # a bare number is a pincode only when the advisor just asked for one
    assert "pincode" not in nlu.extract("226101")
    assert nlu.extract("226101", ["pincode"])["pincode"] == "226101"
    assert "pincode" not in nlu.extract("shopping budget 150000")


def test_current_spend_in_indian_languages_does_not_steal_the_budget():
    out = nlu.extract("अभी हम 1500 रुपये देते हैं, बजट 2500 है")
    assert out["current_monthly_spend_inr"] == 1500 and out["monthly_budget_inr"] == 2500
    out = nlu.extract("अभी बजट 2000 रुपये है")
    assert out.get("monthly_budget_inr") == 2000 and "current_monthly_spend_inr" not in out
    assert nlu.extract("we currently pay 1200 for internet")["current_monthly_spend_inr"] == 1200


# --- conversation -------------------------------------------------------------------------------
def _start(client, lang):
    r = client.post(f"{API}/sessions", json={"language": lang})
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


def _say(client, sid, text):
    r = client.post(f"{API}/sessions/{sid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def _rec_text(turn):
    return next(m["text"] for m in turn["messages"] if m["kind"] == "recommendation")


def test_advisor_asks_for_the_pincode_then_switches_to_airfiber(client):
    sid = _start(client, "en")
    t = _say(client, sid, "I run a pharmacy in Lucknow with 4 staff, one shop. We have GST. "
                          "Need UPI billing and backup internet. We currently pay 1500 a month.")
    assert t["recommendation"]["lines"][0]["product_id"] == "P01"
    text = _rec_text(t)
    assert "pincode" in text.lower() and "₹1,500/month today" in text
    t = _say(client, sid, NO_FIBRE)
    rec = t["recommendation"]
    assert rec["lines"][0]["product_id"] == "P04" and rec["feasibility"]["fibre_available"] is False
    assert "Fibre isn't available at pincode 226101" in _rec_text(t)
    assert rec["spend"]["current_monthly_inr"] == 1500


def test_hindi_owner_gets_feasibility_and_savings_in_hindi(client):
    sid = _start(client, "hi")
    t = _say(client, sid, "लखनऊ में मेरी दवा की दुकान है, 4 लोग काम करते हैं, GST है। UPI बिलिंग चाहिए। "
                          "अभी हम 1500 रुपये देते हैं। पिन कोड 411001 है।")
    if t.get("recommendation") is None:  # the advisor may still ask one question
        t = _say(client, sid, "बस इतना ही, सुझाव दीजिए")
    text = _rec_text(t)
    assert "पिन कोड 411001 पर फाइबर उपलब्ध है" in text
    assert "आप अभी लगभग ₹1,500/महीना देते हैं" in text
