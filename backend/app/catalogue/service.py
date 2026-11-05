"""Catalogue eligibility + recommendation engine (deterministic).

OWNERSHIP: commerce agent. CONTRACT (used by advisor, quote, whatsapp):
the signatures below must keep working exactly as documented.
Implementation lives in eligibility.py / recommender.py / segments.py; rules are
specified in docs/ADVISOR_RULES.md.
"""

from __future__ import annotations

from app.catalogue import eligibility as _elig
from app.catalogue import recommender as _rec
from app.catalogue.segments import classify_business_type, classify_detail, list_cities, lookup_city  # noqa: F401
from app.schemas.commerce import Recommendation
from app.schemas.common import BusinessProfile, CartLine, EligibilityIssue

normalize_needs = _rec.normalize_needs
effective_context = _rec.effective_context


def check_eligibility(profile: BusinessProfile, cart: list[CartLine]) -> list[EligibilityIssue]:
    """Validate a cart against catalogue rules for this business profile.

    Returns [] when the cart is fully valid. Checks: unknown product, city tier,
    min employees, min sites, GSTIN requirement, requires_one_of base products
    present in the same cart. Messages are user-facing plain English; the three
    spec'd messages must be verbatim (see docs/ADVISOR_RULES.md).
    Unknown facts (has_gstin/employee_count/city None) yield severity='warning'.
    """
    return _elig.check_eligibility(profile, cart)


def recommend(profile: BusinessProfile) -> Recommendation:
    """Build the best eligible bundle for a (possibly partial) profile."""
    return _rec.recommend(profile)
