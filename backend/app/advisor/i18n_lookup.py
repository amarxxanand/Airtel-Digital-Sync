"""Small public lookup over the advisor's localized texts (no advisor internals leak out).

Other modules (quote, ...) use this to localize customer-facing strings with an
English fallback. OWNERSHIP: advisor agent.
"""

from __future__ import annotations

from typing import Any

from app.advisor import nlg
from app.schemas.common import BusinessProfile


def norm_lang(lang: str | None) -> str:
    return nlg.norm_lang(lang)


def localized_reason(reason_key: str | None, product_id: str, lang: str | None, default: str | None) -> str | None:
    """Per-product rationale in ``lang``: reason_key -> why.<pid> -> ``default`` (English)."""
    code = nlg.norm_lang(lang)
    if code == "en":
        return default
    strings = nlg._strings(code)
    if reason_key and reason_key in strings:
        return strings[reason_key]
    return strings.get(f"why.{product_id}") or default


def text(lang: str | None, key: str, default: str | None = None, **kw: object) -> str:
    """Localized template by key (English fallback, then ``default``, then the key)."""
    code = nlg.norm_lang(lang)
    for c in (code, "en"):
        s = nlg._strings(c).get(key)
        if s is not None:
            return s.format_map(nlg._Safe(**kw)) if kw else s
    return default if default is not None else key


def issue_text(issue: Any, profile: BusinessProfile, lang: str | None) -> str:
    """Eligibility issue message in ``lang`` (the English ``issue.message`` when no template fits)."""
    return nlg._issue_text(issue, profile, nlg.norm_lang(lang))


def business_type_label(business_type: str | None, lang: str | None) -> str | None:
    """Localized name of a known business type (e.g. 'Kirana store'); None for English or unknown types."""
    code = nlg.norm_lang(lang)
    key = nlg._BT_KEY.get((business_type or "").strip().lower())
    return nlg.t(code, key) if code != "en" and key and nlg.has(code, key) else None
