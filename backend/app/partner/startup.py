"""Seed demo partners (idempotent). OWNERSHIP: ml-partner agent."""

from __future__ import annotations

import logging

from app.core.db import get_sessionmaker, init_db
from app.partner.models import Partner

log = logging.getLogger("app.partner")

# code, name, type, city, state, languages, commission rate factor (%)
DEMO_PARTNERS = [
    ("CP-PUNE-014", "Sahyadri Digital Services", "channel_partner", "Pune", "Maharashtra", ["mr", "hi", "en"], 100),
    ("CP-INDORE-007", "Malwa Business Connect", "channel_partner", "Indore", "Madhya Pradesh", ["hi", "en"], 100),
    ("CP-CHENNAI-021", "Marina Tech Partners", "channel_partner", "Chennai", "Tamil Nadu", ["ta", "en", "te"], 110),
    ("CP-AHMEDABAD-003", "Sabarmati Telecom Hub", "channel_partner", "Ahmedabad", "Gujarat", ["gu", "hi", "en"], 100),
    ("CP-KOCHI-009", "Malabar Business Desk", "channel_partner", "Kochi", "Kerala", ["ml", "en", "ta"], 105),
    ("CP-LUDHIANA-012", "Doaba Enterprise Services", "channel_partner", "Ludhiana", "Punjab", ["pa", "hi", "en"], 100),
    ("FS-REP-221", "Rohit Deshmukh (Field rep)", "field_rep", "Nagpur", "Maharashtra", ["mr", "hi", "en"], 60),
    ("FS-REP-318", "Ananya Gowda (Field rep)", "field_rep", "Bengaluru", "Karnataka", ["kn", "te", "en"], 60),
    ("CP-KOLKATA-005", "Hooghly Biz Partners", "channel_partner", "Kolkata", "West Bengal", ["bn", "hi", "en"], 100),
]


def seed_partners() -> int:
    init_db()
    db = get_sessionmaker()()
    created = 0
    try:
        for code, name, ptype, city, state, langs, rate in DEMO_PARTNERS:
            if db.get(Partner, code) is None:
                db.add(Partner(code=code, name=name, type=ptype, city=city, state=state, languages=langs, commission_rate_pct=float(rate)))
                created += 1
        db.commit()
    finally:
        db.close()
    return created


def on_startup() -> None:
    n = seed_partners()
    if n:
        log.info("seeded %d demo partners", n)
