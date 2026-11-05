"""Mock government registries (GSTN / Udyam): exact lookups, OCR-aware GSTIN
resolution, typo-correction candidates and name+city search for auto-fill."""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from app.core.data import gstin_registry, udyam_registry, udyam_registry_df
from app.kyc import validators as v


def lookup_gstin(gstin: str | None) -> dict | None:
    if not gstin:
        return None
    return gstin_registry().get(gstin.strip().upper())


def lookup_udyam(udyam: str | None) -> dict | None:
    if not udyam:
        return None
    return udyam_registry().get(udyam.strip().upper())


def _name_score(rec: dict, names: list[str]) -> float:
    names = [n for n in names if n]
    if not names:
        return 0.0
    keys = [rec.get("legal_name", ""), rec.get("trade_name", ""), rec.get("enterprise_name", "")]
    return max(fuzz.token_sort_ratio(n.lower(), k.lower()) for n in names for k in keys if k)


@dataclass
class GstinResolution:
    read: str  # OCR reading after positional coercion
    value: str  # what the document says (best reading)
    status: str  # exact | ocr_corrected | typo_suspected | not_found | invalid_format | missing
    format_valid: bool = False
    checksum_valid: bool = False
    record: dict | None = None  # registry record for `value`
    suggestion: str | None = None  # corrected GSTIN (customer must confirm)
    suggestion_record: dict | None = None
    notes: list[str] = field(default_factory=list)


def resolve_gstin(read: str | None, names: list[str] | None = None) -> GstinResolution:
    """Turn an OCR reading into the printed GSTIN + registry verdict.

    Order: exact -> length repair -> OCR-confusable single swap (silent) ->
    checksum-guided single-substitution typo search (suggestion only).
    """
    names = names or []
    if not read:
        return GstinResolution(read="", value="", status="missing")
    g = v.coerce_gstin(read)
    res = GstinResolution(read=g, value=g, status="not_found")
    res.format_valid = v.gstin_format_valid(g)
    res.checksum_valid = v.gstin_checksum_valid(g)

    def pick(cands: list[str]) -> str | None:
        hits = [c for c in dict.fromkeys(cands) if lookup_gstin(c)]
        if not hits:
            return None
        hits.sort(key=lambda c: -_name_score(lookup_gstin(c) or {}, names))
        return hits[0]

    if res.format_valid and res.checksum_valid and lookup_gstin(g):
        res.status, res.record = "exact", lookup_gstin(g)
        return res
    if len(g) != 15:
        hit = pick(v.length_repair_candidates(g))
        if hit:
            res.value, res.status, res.record = hit, "ocr_corrected", lookup_gstin(hit)
            res.format_valid = res.checksum_valid = True
            res.notes.append("length_repaired")
            return res
        cands = v.length_repair_candidates(g)
        if len(cands) == 1:
            g = cands[0]
            res.value = g
            res.format_valid, res.checksum_valid = True, True
    if not res.checksum_valid and len(g) == 15:
        hit = pick(v.confusable_variants(g))
        if hit:
            res.value, res.status, res.record = hit, "ocr_corrected", lookup_gstin(hit)
            res.format_valid = res.checksum_valid = True
            res.notes.append("ocr_confusable_corrected")
            return res
    if len(g) != 15 or not v.GSTIN_RE.match(g):
        res.status = "invalid_format"
        res.format_valid = False
        return res
    # Typo search: printed number is wrong (checksum fails) or unknown to GSTN.
    hit = pick(v.single_substitution_variants(g))
    if hit:
        res.suggestion, res.suggestion_record = hit, lookup_gstin(hit)
        if hit[14] != g[14] and hit[14] in v.confusables(g[14]) and hit[:14] != g[:14]:
            # The check char read (e.g. '0') is OCR-ambiguous; the suggestion
            # shows how it is printed ('O').
            res.value = g[:14] + hit[14]
            res.checksum_valid = v.gstin_checksum_valid(res.value)
        res.status = "typo_suspected"
        return res
    res.status = "not_found"
    return res


def search_udyam(name: str | None, city: str | None = None, state: str | None = None,
                 *, min_score: float = 92.0, limit: int = 5) -> list[dict]:
    """Registry search by enterprise name (+ city / state) for auto-fill."""
    if not name:
        return []
    df = udyam_registry_df()
    out = []
    for rec in df.to_dict(orient="records"):
        sc = fuzz.token_sort_ratio(name.lower(), rec["enterprise_name"].lower())
        if sc < min_score:
            continue
        if city and rec["city"].strip().lower() != city.strip().lower():
            continue
        if state and rec["state"].strip().lower() != state.strip().lower():
            continue
        out.append({**rec, "score": round(sc, 1)})
    out.sort(key=lambda r: -r["score"])
    return out[:limit]


def suggest_udyam(name: str | None, city: str | None, state: str | None) -> dict | None:
    """Unique same-city registry match -> auto-fill suggestion, else None."""
    hits = search_udyam(name, city, state)
    if len(hits) == 1 or (hits and hits[0]["score"] >= 99 and (len(hits) == 1 or hits[1]["score"] < 99)):
        return hits[0]
    return None


def resolve_udyam(read: str | None) -> tuple[str | None, dict | None, list[str]]:
    """(value, record, notes) with OCR coercion and a confusable-digit retry."""
    if not read:
        return None, None, []
    u = v.coerce_udyam(read)
    rec = lookup_udyam(u)
    if rec or not v.udyam_format_valid(u):
        return u, rec, []
    return u, None, []
