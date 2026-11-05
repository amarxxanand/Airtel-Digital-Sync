"""Demo data for the partner portal: a few journeys (stalled + activated) with attribution.

Idempotent: journeys use fixed ids (J-DEMO-*). Triggered by POST /api/v1/partner/demo/seed.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.events import Journey, JourneyEvent, track_event
from app.partner.service import record_attribution

# id, channel, language, partner, business, segment, city, stage path, stage_detail, idle_min, monthly, profile
DEMO = [
    ("J-DEMO-KYC", "web", "mr", "CP-PUNE-014", "Gokhale Stationery & Xerox", "micro", "Pune",
     ["advisor_started", "needs_assessed", "recommended", "quote_created", "quote_accepted", "kyc_started", "kyc_document_uploaded", "kyc_failed"],
     "Electricity bill older than 90 days", 35, 3400, {"has_gstin": False, "has_udyam": True, "city_tier": 1, "employee_count": 4}),
    ("J-DEMO-QUOTE", "whatsapp", "hi", None, "Sharma Diagnostics", "prof", "Indore",
     ["advisor_started", "needs_assessed", "recommended", "quote_created"], None, 42, 14800,
     {"has_gstin": True, "has_udyam": True, "city_tier": 2, "employee_count": 22}),
    ("J-DEMO-NEEDS", "web", "ta", "CP-CHENNAI-021", "Kumar Auto Components", "mfg", "Chennai",
     ["advisor_started", "needs_assessed"], None, 18, None, {"has_gstin": False, "city_tier": 1, "employee_count": 40}),
    ("J-DEMO-FRESH", "web", "en", "CP-PUNE-014", "Just Started Traders", "micro", "Pune", ["advisor_started"], None, 1, None, {}),
    ("J-DEMO-ACTIVE", "assisted", "mr", "CP-PUNE-014", "Patil Hardware", "micro", "Pune",
     ["advisor_started", "needs_assessed", "recommended", "quote_created", "quote_accepted", "kyc_started", "kyc_verified", "order_placed", "activated"],
     None, 600, 2900, {"has_gstin": True, "has_udyam": True, "city_tier": 1, "employee_count": 5}),
]


def seed_demo_journeys(db: Session) -> dict:
    created = 0
    for jid, channel, lang, partner, name, seg, city, path, detail, idle, monthly, profile in DEMO:
        if db.get(Journey, jid) is not None:
            continue
        j = Journey(id=jid, channel=channel, language=lang, partner_code=partner, business_name=name, segment=seg, city=city,
                    profile_json={**profile, "city": city, "segment": seg, "preferred_language": lang}, monthly_value_inr=monthly,
                    contact_phone="98" + "7654" + "3210" if jid == "J-DEMO-KYC" else None,
                    quote_id=f"Q-{jid}" if monthly else None, order_id=f"O-{jid}" if "order_placed" in path else None)
        db.add(j)
        db.flush()
        for s in path:
            track_event(db, jid, s, f"demo_{s}", stage_detail=detail if s == path[-1] else None)
        last = utcnow() - timedelta(minutes=idle)
        j.last_event_at = last
        j.created_at = last - timedelta(hours=3 if jid == "J-DEMO-ACTIVE" else 0.5)
        for e in db.query(JourneyEvent).filter(JourneyEvent.journey_id == jid):
            e.ts = last
        if partner:
            record_attribution(db, partner_code=partner, event="lead", journey_id=jid, ref_id=f"lead-{jid}")
            if monthly:
                record_attribution(db, partner_code=partner, event="quote", journey_id=jid, ref_id=f"Q-{jid}", value_inr=monthly)
            if "order_placed" in path:
                record_attribution(db, partner_code=partner, event="order", journey_id=jid, ref_id=f"O-{jid}", value_inr=monthly)
            if "activated" in path:
                record_attribution(db, partner_code=partner, event="activation", journey_id=jid, ref_id=f"A-{jid}", value_inr=monthly)
        created += 1
    db.commit()
    return {"created": created, "journeys": [d[0] for d in DEMO]}
