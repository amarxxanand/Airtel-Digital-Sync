"""HTTP routes for the ml module. OWNERSHIP: ml-partner agent."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.data import leads_df
from app.core.privacy import mask_gstin, mask_person_name, mask_udyam
from app.ml import insights as insights_mod
from app.ml import service
from app.ml.drop_reasons import category, is_digitally_fixable, play, recoverability
from app.schemas.leads import LeadFeatures, LeadScoreOut

router = APIRouter(prefix="/api/v1/leads", tags=["ml"])


class BatchIn(BaseModel):
    leads: list[LeadFeatures] = Field(default_factory=list, max_length=1000)


@router.post("/propensity-score", response_model=LeadScoreOut)
def propensity_score(features: LeadFeatures) -> LeadScoreOut:
    return service.score_leads([features])[0]


@router.post("/propensity-score/batch")
def propensity_score_batch(body: BatchIn | list[LeadFeatures]) -> dict:
    items = body.leads if isinstance(body, BatchIn) else body
    if len(items) > 1000:
        raise HTTPException(status_code=413, detail="Max 1000 leads per batch")
    scores = service.score_leads(items)
    return {"count": len(scores), "model_version": scores[0].model_version if scores else None, "scores": scores}


@router.get("/model-card")
def get_model_card() -> dict:
    return service.model_card()


@router.get("/insights")
def get_insights() -> dict:
    return insights_mod.load_insights()


@router.get("/{lead_id}")
def get_lead(lead_id: str) -> dict:
    df = leads_df()
    row = df[df["lead_id"] == lead_id.upper()]
    if row.empty:
        raise HTTPException(status_code=404, detail="Lead not found")
    r = {k: (None if v != v else v) for k, v in row.iloc[0].to_dict().items()}
    score = service.historical_scores()[r["lead_id"]]
    reason = r.get("drop_reason")
    lead = {
        k: r[k] for k in (
            "lead_id", "created_date", "lead_source", "business_name", "business_type", "segment", "city", "city_tier", "state",
            "preferred_language", "employee_count", "num_sites", "annual_turnover_band", "has_gstin", "has_udyam",
            "current_internet", "current_provider", "monthly_telecom_spend_inr", "products_of_interest", "contact_role",
            "stage_reached", "outcome", "drop_reason", "contacted_date", "needs_assessed_date", "quote_accepted_date",
            "kyc_complete_date", "activated_date", "days_lead_to_activation", "customer_follow_up_calls", "bundle_products",
            "monthly_bundle_value_inr", "contract_months", "churned_within_6_months", "nps_score",
        )
    }
    lead.update(
        contact_name=mask_person_name(r.get("contact_name")),
        gstin=mask_gstin(r.get("gstin")), udyam_number=mask_udyam(r.get("udyam_number")),
    )
    recovery = None
    if r.get("outcome") == "Dropped":
        recovery = {"category": category(reason), "recoverability": recoverability(reason),
                    "digitally_fixable": is_digitally_fixable(reason), "play": play(reason)}
    return {"lead": lead, "score": score, "recovery": recovery}
