"""Fibre feasibility by pincode, checked before the quote (mock coverage map).

Why: in smb_leads.csv, tier-2 businesses that finished KYC still dropped 48% of the time (tier 1: 27%), and most of
those drops were fulfilment failures found only after KYC: "Installation delayed beyond 21 days" and "Site not
feasible for fibre". Checking coverage while the owner is still choosing lets the advisor offer 5G AirFiber up front
instead of losing the customer at the feasibility milestone.

Production: call Accel's network-planning / GIS feasibility API for the pincode (later the exact address).
Here: a deterministic mock, calibrated to the data. "Site not feasible for fibre" ended 14 of 304 tier-1 (4.6%) and
27 of 284 tier-2 (9.5%) journeys that reached KYC, so a pincode lacks fibre with that probability for its city tier.
The same pincode always gives the same answer, and DEMO_PINCODES fixes two answers so the demo is repeatable.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache

from app.core.data import products
from app.schemas.commerce import Feasibility

FIBRE_PRODUCTS = frozenset({"P01", "P02", "P03", "P05", "P06"})  # fibre broadband and leased lines
AIRFIBER = "P04"
NO_FIBRE_RATE = {1: 0.046, 2: 0.095}
DEFAULT_NO_FIBRE_RATE = 0.07  # city tier unknown: the all-India share (41 / 588)
DEMO_PINCODES = {"226101": False, "411001": True}  # demo script: no fibre / fibre available
PINCODE_RE = re.compile(r"^[1-9]\d{5}$")


def valid_pincode(pincode: str | None) -> bool:
    return bool(pincode and PINCODE_RE.match(pincode))


@lru_cache(maxsize=4096)
def fibre_available(pincode: str, city_tier: int | None = None) -> bool:
    if pincode in DEMO_PINCODES:
        return DEMO_PINCODES[pincode]
    h = int(hashlib.sha256(f"accel-fibre-coverage:{pincode}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return h >= NO_FIBRE_RATE.get(city_tier or 0, DEFAULT_NO_FIBRE_RATE)


def check(pincode: str | None, city_tier: int | None = None) -> Feasibility | None:
    """None when no valid pincode is known yet (the advisor then asks for it)."""
    if not valid_pincode(pincode):
        return None
    ok = fibre_available(pincode, city_tier)  # type: ignore[arg-type]
    return Feasibility(pincode=pincode, fibre_available=ok,  # type: ignore[arg-type]
                       fibre_install_days=products()["P01"].install_days if ok else None,
                       airfiber_install_days=products()[AIRFIBER].install_days)
