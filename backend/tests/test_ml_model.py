"""ML: training reproducibility, scoring, explanations, insights, HTTP routes."""

from __future__ import annotations

import pytest

from app.ml import insights, service
from app.ml.features import row_features
from app.ml.train import train
from app.schemas.leads import LeadFeatures


@pytest.fixture(scope="module")
def card():
    c = train(save=True)
    service.reset_cache()
    return c


def test_cv_auc_reproduces_baseline(card):
    m = card["metrics"]
    assert 0.70 <= m["roc_auc_mean"] <= 0.75
    assert 0.14 <= m["pr_auc_mean"] <= 0.19
    assert m["lift_top10"] > 2.0
    assert card["odds_ratios"]["has_gstin"] == pytest.approx(3.63, abs=0.1)
    assert card["odds_ratios"]["lead_source_Referral"] == pytest.approx(2.30, abs=0.05)


def test_tiers_not_degenerate(card):
    t = card["tiers_oof"]
    assert t["High Propensity"]["activation_rate"] > t["Medium Risk"]["activation_rate"] > t["High Risk"]["activation_rate"]
    for v in t.values():
        assert 0.05 < v["share"] < 0.7


def test_feature_mapping_codes_and_labels():
    a = row_features({"segment": "micro", "preferred_language": "mr", "city_tier": 2, "current_provider": "Accel (mobile only)", "has_gstin": "Y", "lead_source": "Referral"})
    b = row_features({"segment": "Micro retail & services", "preferred_language": "Marathi", "city_tier": 2, "current_provider": "Accel", "has_gstin": True, "lead_source": "referral"})
    assert a["segment"] == b["segment"] == "Micro retail & services"
    assert a["regional_language"] == b["regional_language"] == 1.0
    assert a["existing_accel"] == b["existing_accel"] == 1.0 and a["has_gstin"] == b["has_gstin"] == 1.0
    assert row_features({"preferred_language": "hi"})["regional_language"] == 0.0
    assert row_features({"preferred_language": "English"})["regional_language"] == 0.0


def test_no_gstin_explanation_and_action(card):
    s = service.score_lead(LeadFeatures(has_gstin=False, lead_source="Website form", segment="micro", city_tier=1, preferred_language="en", current_provider="Competitor A", has_udyam=False))
    assert any("No GSTIN" in f.label for f in s.top_risk_factors)
    assert s.top_risk_factors[0].impact < 0
    assert s.risk_tier == "High Risk"
    assert "assisted GST" in s.recommended_action
    assert all(f.impact > 0 for f in s.top_positive_factors)


def test_strong_lead_scores_high(card):
    s = service.score_lead(LeadFeatures(has_gstin=True, lead_source="Referral", segment="prof", city_tier=1, preferred_language="hi", current_provider="Accel"))
    assert s.risk_tier == "High Propensity" and s.propensity_score > 0.2
    assert s.top_positive_factors and not any("GSTIN" in f.label and f.impact < 0 for f in s.top_risk_factors)
    assert service.score_lead(LeadFeatures(has_gstin=True, lead_source="Referral")).propensity_score > service.score_lead(LeadFeatures(has_gstin=False, lead_source="Referral")).propensity_score


def test_missing_fields_and_unknowns_do_not_crash(card):
    s = service.score_lead(LeadFeatures())
    assert 0 < s.propensity_score < 0.2
    assert s.top_risk_factors == [] and s.top_positive_factors == []
    s2 = service.score_lead(LeadFeatures(lead_source="Smoke signal", segment="???", preferred_language="Klingon"))
    assert 0 <= s2.propensity_score <= 1


def test_regional_language_and_whatsapp_labels(card):
    s = service.score_lead(LeadFeatures(has_gstin=True, lead_source="WhatsApp campaign", segment="prof", city_tier=2, preferred_language="ta", current_provider="Competitor B", has_udyam=True))
    labels = " | ".join(f.label for f in s.top_risk_factors)
    assert "WhatsApp campaign lead" in labels
    assert "Regional-language owner" in labels or "Tier-2" in labels


def test_drop_reason_steers_action(card):
    s = service.score_lead(LeadFeatures(has_gstin=True, lead_source="Field sales", drop_reason="Price too high", stage_reached="Needs assessed"))
    assert "24-month" in s.recommended_action


def test_insights_funnel_matches_case():
    d = insights.compute_insights()
    assert [f["leads"] for f in d["funnel"]] == [5000, 3406, 1974, 861, 588, 368]
    assert d["funnel"][-1]["cumulative_pct"] == 7.36
    k = d["kpis"]
    assert k["avg_days_lead_to_activation"] == 17.6 and round(k["avg_follow_up_calls"]) == 3
    assert 14500 < k["blended_cac_inr"] < 15500
    assert k["activation_rate_with_gstin_pct"] == 9.6 and k["activation_rate_without_gstin_pct"] == 2.0
    assert sum(r["count"] for r in d["drop_reasons"]["by_reason"]) == 5000 - 368
    assert d["drop_reasons"]["digitally_fixable_share_pct"] > 30


def test_historical_scores_cover_all(card):
    h = service.historical_scores()
    assert len(h) == 5000
    assert abs(sum(v.propensity_score for v in h.values()) / 5000 - 0.0736) < 0.01


def test_http_endpoints(client, card):
    r = client.post("/api/v1/leads/propensity-score", json={"has_gstin": False, "lead_source": "WhatsApp campaign", "segment": "micro"})
    assert r.status_code == 200 and r.json()["risk_tier"] == "High Risk"
    assert any("No GSTIN" in f["label"] for f in r.json()["top_risk_factors"])
    b = client.post("/api/v1/leads/propensity-score/batch", json={"leads": [{"has_gstin": True}, {"has_gstin": False}]})
    assert b.status_code == 200 and b.json()["count"] == 2
    assert client.post("/api/v1/leads/propensity-score/batch", json=[{"has_gstin": True}]).json()["count"] == 1
    mc = client.get("/api/v1/leads/model-card").json()
    assert mc["metrics"]["roc_auc_mean"] > 0.7 and "thresholds" in mc
    ins = client.get("/api/v1/leads/insights").json()
    assert ins["funnel"][0]["leads"] == 5000
    lead = client.get("/api/v1/leads/L00002").json()
    assert lead["lead"]["lead_id"] == "L00002" and "score" in lead
    assert lead["lead"]["contact_name"] == "Sneha R." and "*" in lead["lead"]["gstin"]
    assert client.get("/api/v1/leads/L99999").status_code == 404
    h = client.get("/api/v1/health").json()
    assert h["ml"]["version"]
