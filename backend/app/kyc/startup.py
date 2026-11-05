"""KYC startup hook: purge encrypted review copies past their retention window."""

from __future__ import annotations

import logging

log = logging.getLogger("app.kyc")


def on_startup() -> None:
    from app.core.db import get_sessionmaker
    from app.kyc.service import purge_expired

    db = get_sessionmaker()()
    try:
        n = purge_expired(db)
        if n:
            log.info("kyc: purged %d expired document copies", n)
    finally:
        db.close()
