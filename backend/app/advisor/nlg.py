"""Templates + (optional, validated) LLM polish. OWNERSHIP: advisor agent.

All facts (products, quantities, prices) come from the deterministic
``Recommendation``; this module only phrases them. LLM output is accepted only
if every rupee amount and product name it mentions exists in the template
facts, otherwise the template text is used.
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.catalogue.feasibility import FIBRE_PRODUCTS
from app.core.data import products
from app.schemas.commerce import QuoteOut, Recommendation
from app.schemas.common import LANGUAGES, BusinessProfile

log = logging.getLogger("app.advisor.nlg")
_DIR = Path(__file__).resolve().parent / "i18n"
SUPPORTED = tuple(LANGUAGES)


@lru_cache(maxsize=None)
def _strings(lang: str) -> dict[str, str]:
    try:
        return json.loads((_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def norm_lang(lang: str | None) -> str:
    code = (lang or "en").split("-")[0].lower()
    return code if code in SUPPORTED else "en"


def has(lang: str, key: str) -> bool:
    return key in _strings(norm_lang(lang))


def t(lang: str | None, key: str, **kw: Any) -> str:
    lang = norm_lang(lang)
    s = _strings(lang).get(key)
    if s is None:
        s = _strings("en").get(key, key)
    return s.format_map(_Safe(**kw)) if kw else s


def inr(n: int | float | None) -> str:
    """Indian digit grouping: 125000 -> '₹1,25,000'."""
    if n is None:
        return "₹0"
    n = int(round(n))
    neg, s = n < 0, str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return ("-" if neg else "") + "₹" + s


# ---------------------------------------------------------------------------
# Business label
# ---------------------------------------------------------------------------
_BT_KEY = {
    "kirana store": "bt.kirana", "pharmacy": "bt.pharmacy", "salon": "bt.salon", "dental clinic": "bt.clinic",
    "physiotherapy clinic": "bt.clinic", "ca firm": "bt.ca", "coaching centre": "bt.coaching",
}


def business_label(profile: BusinessProfile, rec: Recommendation | None, lang: str) -> str:
    lang = norm_lang(lang)
    bt = (rec.business_type_canonical if rec else None) or profile.business_type
    if lang == "en":
        return (bt or "business").lower() if bt and not bt.isupper() else (bt or "business")
    key = _BT_KEY.get((bt or "").lower())
    if key and has(lang, key):
        return t(lang, key)
    segment = (rec.segment if rec else None) or profile.segment or "micro"
    return t(lang, f"seg.{segment}")


# ---------------------------------------------------------------------------
# Reasons + explanations
# ---------------------------------------------------------------------------
def reason_for(line: Any, lang: str) -> str:
    """Localized per-line rationale: reason_key -> why.<pid> -> English reason."""
    lang = norm_lang(lang)
    if lang == "en":
        return line.reason
    strings = _strings(lang)
    if line.reason_key and line.reason_key in strings:
        return strings[line.reason_key]
    return strings.get(f"why.{line.product_id}") or line.reason


def explain_text(product_id: str, lang: str) -> str:
    lang = norm_lang(lang)
    p = products().get(product_id)
    if p is None:
        return t(lang, "explain_unknown")
    strings = _strings(lang)
    if f"explain.{product_id}" in strings:
        return strings[f"explain.{product_id}"]
    if lang != "en" and f"why.{product_id}" in strings:
        return f"{p.product_name}: {strings[f'why.{product_id}']}"
    en = _strings("en")
    return en.get(f"explain.{product_id}") or f"{p.product_name}: {p.description}."


# ---------------------------------------------------------------------------
# Recommendation message
# ---------------------------------------------------------------------------
def recommendation_text(
    rec: Recommendation, profile: BusinessProfile, lang: str, preview: QuoteOut | None = None
) -> tuple[str, dict[str, str]]:
    lang = norm_lang(lang)
    reasons: dict[str, str] = {}
    biz = business_label(profile, rec, lang)
    out: list[str] = []
    if profile.city:
        out.append(t(lang, "rec_intro", business=biz, city=profile.city))
    else:
        out.append(t(lang, "rec_intro_nocity", business=biz))
    for ln in rec.lines:
        key = "line" if ln.quantity > 1 else "line_one"
        out.append(t(lang, key, name=ln.product_name, qty=ln.quantity, monthly=inr(ln.monthly_inr)))
        r = reason_for(ln, lang)
        reasons[ln.product_id] = r
        out.append(t(lang, "why", reason=r))
    out.append("")
    monthly = rec.monthly_total_inr
    if preview is not None and preview.discount_inr:
        out.append(t(lang, "total_discount", monthly=inr(monthly), pct=int(round(preview.discount_pct * 100)),
                     months=preview.contract_months, monthly_gst=inr(preview.monthly_total_inr)))
    else:
        gst_total = preview.monthly_total_inr if preview is not None else int(round(monthly * 1.18 + 1e-9))
        out.append(t(lang, "total", monthly=inr(monthly), monthly_gst=inr(gst_total)))
    if rec.one_time_total_inr:
        out.append(t(lang, "one_time", one_time=inr(rec.one_time_total_inr)))
    else:
        out.append(t(lang, "one_time_none"))
    out.append(t(lang, "contract", months=rec.contract_months))
    if profile.monthly_budget_inr:
        if rec.within_budget is False:
            out.append(t(lang, "over_budget", budget=inr(profile.monthly_budget_inr)))
        elif rec.within_budget:
            out.append(t(lang, "within_budget", budget=inr(profile.monthly_budget_inr)))
    if rec.spend is not None:
        s = rec.spend
        out.append(t(lang, "spend_save" if s.delta_inr <= 0 else "spend_more", current=inr(s.current_monthly_inr),
                     bundle=inr(s.bundle_monthly_inr), delta=inr(abs(s.delta_inr)), year=inr(s.yearly_inr),
                     day=inr(s.per_day_inr), n=s.services))
    out.extend(feasibility_lines(rec, lang))
    if rec.blocked:
        out.append("")
        out.append(t(lang, "blocked_intro"))
        names = {p.product_id: p.product_name for p in products().values()}
        for b in rec.blocked:
            if b.severity != "error":
                continue
            out.append(t(lang, "blocked_line", name=names.get(b.product_id, b.product_id),
                         reason=_blocked_reason(b, lang)))
    if rec.nudges or (profile.has_gstin is False and any(b.code == "REQUIRES_GSTIN" for b in rec.blocked)):
        out.append(t(lang, "nudge_gst"))
    if rec.addons:
        out.append("")
        out.append(t(lang, "optional_intro"))
        for ln in rec.addons[:4]:
            out.append(t(lang, "optional_line", name=ln.product_name, monthly=inr(ln.monthly_inr)))
            reasons.setdefault(ln.product_id, reason_for(ln, lang))
    if lang == "en":
        if rec.peer_insight:
            out.append("")
            out.append(rec.peer_insight)
        if rec.assumptions:
            out.append(t(lang, "assumptions", items="; ".join(rec.assumptions)))
    out.append("")
    out.append(t(lang, "next_steps"))
    return "\n".join(out).replace("\n\n\n", "\n\n").strip(), reasons


_BLOCK_KEYS = {"REQUIRES_GSTIN": "block.gstin", "CITY_TIER": "block.tier", "MIN_EMPLOYEES": "block.employees",
               "MIN_SITES": "block.sites", "REQUIRES_BASE": "block.base", "FIBRE_NOT_FEASIBLE": "block.fibre"}


def needs_pincode(rec: Recommendation) -> bool:
    """The bundle relies on a fibre line and coverage at the site is not checked yet."""
    return rec.feasibility is None and any(ln.product_id in FIBRE_PRODUCTS for ln in rec.lines)


def feasibility_lines(rec: Recommendation, lang: str) -> list[str]:
    f = rec.feasibility
    if f is None:
        return [t(lang, "feas_ask")] if needs_pincode(rec) else []
    if not f.fibre_available:
        return [t(lang, "feas_no", pincode=f.pincode, days=f.airfiber_install_days)]
    fibre = next((ln for ln in rec.lines if ln.product_id in FIBRE_PRODUCTS), None)
    return [t(lang, "feas_ok", pincode=f.pincode, days=fibre.install_days)] if fibre else []


def _blocked_reason(issue: Any, lang: str) -> str:
    key = _BLOCK_KEYS.get(issue.code)
    if lang != "en" and key and has(lang, key):
        return t(lang, key)
    return issue.message


# ---------------------------------------------------------------------------
# Localized recommendation surface (segment label, blocked messages, nudges)
# ---------------------------------------------------------------------------
def _issue_text(issue: Any, profile: BusinessProfile, lang: str) -> str:
    """Localized eligibility message; English ``issue.message`` when no template fits."""
    p = products().get(issue.product_id)
    if p is None:
        return issue.message
    warn = issue.severity != "error"
    tiers = "/".join(map(str, p.city_tiers))
    kw: dict[str, Any] = {"product": p.product_name, "tiers": tiers, "n": 0, "city": profile.city or "",
                          "tier": profile.city_tier or "", "bases": "", "qty": 0, "sites": profile.num_sites or 1}
    code = issue.code
    if code == "CITY_TIER":
        key = "issue.CITY_TIER.warn" if warn else ("issue.CITY_TIER.city" if profile.city and profile.city_tier
                                                     else "issue.CITY_TIER")
    elif code == "MIN_EMPLOYEES":
        kw["n"] = p.min_employees
        key = "issue.MIN_EMPLOYEES.warn" if warn else "issue.MIN_EMPLOYEES"
    elif code == "MIN_SITES":
        kw["n"] = p.min_sites
        key = "issue.MIN_SITES"
    elif code == "REQUIRES_GSTIN":
        key = "issue.REQUIRES_GSTIN.warn" if warn else "issue.REQUIRES_GSTIN"
    elif code == "REQUIRES_BASE":
        kw["bases"] = ", ".join(products()[b].product_name for b in p.requires_one_of if b in products())
        key = "issue.REQUIRES_BASE"
    elif code == "FIBRE_NOT_FEASIBLE" and profile.pincode:
        kw["pincode"] = profile.pincode
        key = "issue.FIBRE_NOT_FEASIBLE"
    else:
        return issue.message
    if lang != "en" and not has(lang, key):
        return issue.message
    if key == "issue.CITY_TIER.city" and not kw["tier"]:
        return issue.message
    return t(lang, key, **kw)


def localize_recommendation(rec: Recommendation, profile: BusinessProfile, lang: str | None) -> Recommendation:
    """Copy of ``rec`` with segment_label, blocked[].message and nudges in ``lang`` (English fallback)."""
    lang = norm_lang(lang)
    if lang == "en":
        return rec
    upd: dict[str, Any] = {}
    if has(lang, f"seg.label.{rec.segment}"):
        upd["segment_label"] = t(lang, f"seg.label.{rec.segment}")
    upd["blocked"] = [b.model_copy(update={"message": _issue_text(b, profile, lang)}) for b in rec.blocked]
    nudges = []
    for n in rec.nudges:
        key = "nudge.gst" if n.startswith("No GSTIN") else ("nudge.udyam" if n.startswith("Registering on Udyam") else None)
        nudges.append(t(lang, key) if key and has(lang, key) else n)
    upd["nudges"] = nudges
    return rec.model_copy(update=upd)


# ---------------------------------------------------------------------------
# LLM polish + validation
# ---------------------------------------------------------------------------
_AMOUNT_RE = re.compile(r"(?:₹|rs\.?|inr|rupees?)\s*([\d,]+)", re.I)
_SCRIPT_RANGES = {"hi": (0x0900, 0x097F), "mr": (0x0900, 0x097F), "bn": (0x0980, 0x09FF), "pa": (0x0A00, 0x0A7F),
                  "gu": (0x0A80, 0x0AFF), "ta": (0x0B80, 0x0BFF), "te": (0x0C00, 0x0C7F), "kn": (0x0C80, 0x0CFF),
                  "ml": (0x0D00, 0x0D7F)}


def amounts_in(text: str) -> set[int]:
    out = set()
    for m in _AMOUNT_RE.finditer(text or ""):
        digits = m.group(1).replace(",", "")
        if digits.isdigit():
            out.add(int(digits))
    return out


def validate_llm_text(text: str, *, allowed_amounts: set[int], allowed_products: set[str], lang: str,
                      required_amounts: set[int] = frozenset()) -> bool:  # type: ignore[assignment]
    """True only if the LLM text introduces no new prices/products and is in the right script."""
    if not text or len(text) < 10 or len(text) > 4000:
        return False
    found = amounts_in(text)
    if not found.issubset(allowed_amounts):
        return False
    if required_amounts and not required_amounts.issubset(found):
        return False
    low = text.lower()
    for p in products().values():
        if p.product_id not in allowed_products and p.product_name.lower() in low:
            return False
    lo_hi = _SCRIPT_RANGES.get(norm_lang(lang))
    if lo_hi:
        letters = [c for c in text if c.isalpha()]
        native = sum(1 for c in letters if lo_hi[0] <= ord(c) <= lo_hi[1])
        if not letters or native / len(letters) < 0.4:
            return False
    return True


def rec_facts(rec: Recommendation, preview: QuoteOut | None = None,
              budget: int | None = None) -> tuple[set[int], set[str]]:
    amounts = {rec.monthly_total_inr, rec.one_time_total_inr}
    if budget:  # the draft repeats the owner's own budget ("fits within your budget of ...")
        amounts.add(budget)
    for ln in [*rec.lines, *rec.addons]:
        amounts.update({ln.monthly_inr, ln.one_time_inr, ln.unit_price_inr})
    if preview is not None:
        amounts.update({preview.monthly_total_inr, preview.monthly_subtotal_inr, preview.discount_inr,
                        preview.monthly_after_discount_inr, preview.monthly_gst_inr, preview.one_time_total_inr,
                        preview.one_time_subtotal_inr, preview.first_bill_inr, preview.total_contract_value_inr})
    else:
        amounts.add(int(round(rec.monthly_total_inr * 1.18 + 1e-9)))
    if rec.spend is not None:
        s = rec.spend
        amounts.update({s.current_monthly_inr, s.bundle_monthly_inr, abs(s.delta_inr), s.per_day_inr, s.yearly_inr})
    prods ={ln.product_id for ln in [*rec.lines, *rec.addons]} | {b.product_id for b in rec.blocked}
    return amounts, prods


POLISH_SYSTEM = (
    "You are Udyam Sathi, a warm, plain-spoken assistant from Accel Business helping a small Indian business. "
    "Rewrite the draft reply in {language}. Keep every product name, number and price EXACTLY as written; "
    "do not add products, prices, discounts or promises. No jargon. Keep the bullet list. Output only the reply."
)


def polish(text: str, lang: str, *, allowed_amounts: set[int], allowed_products: set[str],
           required_amounts: set[int] = frozenset(), provider: Any = None, timeout: float | None = None) -> tuple[str, bool]:  # type: ignore[assignment]
    """-> (text, llm_used). Falls back to the template text on any failure."""
    if provider is None:
        return text, False
    try:
        if not provider.available():
            return text, False
        lang_name = LANGUAGES[norm_lang(lang)]["name"]
        out = provider.complete_text(POLISH_SYSTEM.format(language=lang_name),
                                     [{"role": "user", "content": text}], timeout=timeout)
    except Exception as exc:  # LLMError, timeouts, anything
        log.info("polish fallback: %s", type(exc).__name__)
        return text, False
    out = (out or "").strip()
    if validate_llm_text(out, allowed_amounts=allowed_amounts, allowed_products=allowed_products, lang=lang,
                         required_amounts=required_amounts):
        return out, True
    return text, False
