"""Advisor startup hook: warm the on-host NLU model in the background (provider ``local_nlu`` only).

Loading the INT8 encoder takes a second or two; doing it in a daemon thread keeps startup instant and saves the
first chat turn from paying for it. Other providers need no warmup, so nothing runs for them.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger("app.advisor")


def _warm() -> None:
    from app.advisor.llm import get_provider

    try:
        provider = get_provider()
        if getattr(provider, "name", "") != "local_nlu" or not provider.available():
            log.info("local_nlu warmup skipped: %s", getattr(provider, "last_error", None) or "provider unavailable")
            return
        provider.warmup()
        log.info("local_nlu warm: %s (%s threads)", provider.model, getattr(provider, "threads", "?"))
    except Exception as exc:  # warmup is best effort; the provider records the reason in last_error
        log.warning("local_nlu warmup failed: %s", exc)


def on_startup() -> threading.Thread | None:
    from app.core.config import get_settings

    if get_settings().llm_provider != "local_nlu":
        return None
    t = threading.Thread(target=_warm, name="local-nlu-warmup", daemon=True)
    t.start()
    return t
