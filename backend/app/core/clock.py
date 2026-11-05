"""Business clock. OWNERSHIP: platform.

The dataset defines 2026-07-15 as "today" for every date-based rule. To keep
the demo internally consistent (a bill dated 2026-07-06 is "9 days old", an
order placed "today" gets an ETA a few days after 2026-07-15), all *business*
dates (quote validity, order dates, ETAs, install slots, KYC recency/expiry)
come from ``business_today()``. Audit timestamps (``created_at``) stay real UTC.

Set ``UDYAM_USE_REFERENCE_CLOCK=false`` to run on the real calendar.
"""

from __future__ import annotations

import os
from datetime import date, datetime, time, timezone

from app.core.config import get_settings

IST_OFFSET_HOURS = 5.5


def _use_reference_clock() -> bool:
    return os.getenv("UDYAM_USE_REFERENCE_CLOCK", "true").strip().lower() not in {"0", "false", "no"}


def business_today() -> date:
    """'Today' for business rules: the reference date (default) or the real date."""
    if _use_reference_clock():
        return get_settings().reference_date
    return date.today()


def business_now() -> datetime:
    """Business 'now': business_today() combined with the real UTC time of day."""
    real = datetime.now(timezone.utc)
    return datetime.combine(business_today(), time(real.hour, real.minute, real.second), tzinfo=timezone.utc)
