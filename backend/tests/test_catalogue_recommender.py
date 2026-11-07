"""Recommender passes 100% of the advisor scenarios + safety invariants."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.catalogue.eligibility import has_errors
from app.catalogue.service import check_eligibility, classify_business_type, recommend
from app.catalogue.segments import lookup_city
from app.core.data import leads_df
from app.schemas.common import BusinessProfile, CartLine

SCENARIOS = json.loads((Path(__file__).parent / "fixtures" / "advisor_scenarios.json").read_text(encoding="utf-8"))


def test_fixture_coverage():
    assert len(SCENARIOS) >= 24
    assert {s["expect"]["segment"] for s in SCENARIOS} == {"micro", "prof", "multi", "mfg"}
    langs = {s["language"].split("-")[0] for s in SCENARIOS}
    assert {"hi", "en", "ta", "mr", "bn", "gu", "te", "kn", "pa", "ml"} <= langs


@pytest.mark.parametrize("sc", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_scenario(sc):
    profile = BusinessProfile(**sc["profile"])
    rec = recommend(profile)
    exp = sc["expect"]
    ids = [ln.product_id for ln in rec.lines]
    assert rec.segment == exp["segment"]
    for pid in exp["must_include"]:
        assert pid in ids, f"{pid} missing from {ids}"
    for pid in exp["must_exclude"]:
        assert pid not in ids, f"{pid} should not be in {ids}"
    for pid in exp.get("must_block", []):
        assert pid in [b.product_id for b in rec.blocked]
    if "max_monthly_inr" in exp:
        assert rec.monthly_contract_inr <= exp["max_monthly_inr"]  # what the owner pays on the plan
    # safety: the core bundle and every add-on (with the core) are eligible for the stated profile
    core = [CartLine(product_id=ln.product_id, quantity=ln.quantity) for ln in rec.lines]
    effective = profile.model_copy(update={"has_gstin": profile.has_gstin if profile.has_gstin is not None else False})
    if sc["profile"].get("has_gstin") is None and rec.segment != "micro":
        effective = profile.model_copy(update={"has_gstin": True})
    assert not has_errors(check_eligibility(effective, core)), ids
    for a in rec.addons:
        assert a.optional
        assert not has_errors(check_eligibility(effective, core + [CartLine(product_id=a.product_id, quantity=a.quantity)]))
    # arithmetic + contract
    assert rec.monthly_total_inr == sum(ln.unit_price_inr * ln.quantity for ln in rec.lines)
    needed = max(ln.min_contract_months for ln in rec.lines)
    if rec.contract_months != needed:  # a longer plan is only chosen to reach the catalogue floor for a budget
        assert rec.contract_months == 24 and rec.within_budget and "24-month plan" in rec.budget_note
    assert rec.monthly_contract_inr <= rec.monthly_total_inr
    assert all(ln.reason and ln.reason_key for ln in rec.lines)
    assert rec.summary


def test_never_drops_base_connectivity_under_tiny_budget():
    rec = recommend(BusinessProfile(business_type="Kirana store", city="Delhi", employee_count=2,
                                    has_gstin=False, monthly_budget_inr=100, needs=["upi_pos", "cctv"]))
    ids = [ln.product_id for ln in rec.lines]
    assert ids == ["P04"]
    assert rec.within_budget is False and rec.budget_note
    assert {"P19", "P23"} <= {a.product_id for a in rec.addons}


def test_no_gstin_nudge_and_assumptions():
    rec = recommend(BusinessProfile(business_type="Boutique", city="Pune", has_gstin=False, needs=["whatsapp"]))
    assert any("GST" in n and "Udyam" in n for n in rec.nudges)
    empty = recommend(BusinessProfile())
    assert empty.assumptions and empty.segment == "micro"


def test_peer_insight_uses_segment_when_type_sample_small():
    rec = recommend(BusinessProfile(business_type="Dental clinic", city="Pune", employee_count=6, has_gstin=True))
    assert rec.peer_insight and "professional offices" in rec.peer_insight and "%" in rec.peer_insight


def test_discount_contract_24_for_sdwan():
    rec = recommend(BusinessProfile(business_type="Gym chain", city="Pune", employee_count=30, num_sites=4,
                                    has_gstin=True))
    assert "P10" in [ln.product_id for ln in rec.lines] and rec.contract_months == 24
    base = rec.lines[0]
    assert base.locked_reason and "Managed SD-WAN" in base.locked_reason


def test_every_dataset_business_type_classifies_correctly():
    df = leads_df()[["business_type", "segment"]].drop_duplicates()
    label = {"Micro retail & services": "micro", "Professional offices": "prof",
             "Small multi-site businesses": "multi", "Small manufacturers": "mfg"}
    for bt, seg in df.itertuples(index=False):
        assert classify_business_type(bt) == (label[seg], 1.0), bt


@pytest.mark.parametrize("text,seg", [
    ("किराना दुकान", "micro"), ("kirane ki dukaan", "micro"), ("chemist shop", "micro"), ("மளிகை கடை", "micro"),
    ("CA office", "prof"), ("मेरा क्लिनिक", "prof"), ("tuition classes", "prof"), ("ਵਕੀਲ ਦਾ ਦਫ਼ਤਰ", "prof"),
    ("pharmacy with 4 branches", "multi"), ("restaurant chain", "multi"),
    ("कपड़ा मिल", "mfg"), ("plastic factory", "mfg"), ("কারখানা", "mfg"), ("ಕಾರ್ಖಾನೆ", "mfg"),
])
def test_keyword_classification(text, seg):
    assert classify_business_type(text)[0] == seg


def test_city_lookup():
    for c in leads_df()[["city", "city_tier", "state"]].drop_duplicates().itertuples(index=False):
        info = lookup_city(c.city)
        assert info and info["tier"] == c.city_tier and info["state"] == c.state
    assert lookup_city("Bangalore")["city"] == "Bengaluru"
    assert lookup_city("मुंबई")["tier"] == 1
    assert lookup_city("Atlantis") is None
