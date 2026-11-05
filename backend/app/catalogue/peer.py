"""Peer insight from activated historical leads ("N% of businesses like yours chose X")."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache

from app.core.data import leads_df
from app.schemas.common import SEGMENT_LABEL_TO_CODE

MIN_SAMPLE = 20
MOBILE = {"P07", "P08"}
GROUP_LABEL = {
    "micro": "micro retail and service businesses",
    "prof": "professional offices",
    "multi": "multi-site businesses",
    "mfg": "small manufacturers",
}


def parse_bundle(text: object) -> dict[str, int]:
    """'P01x1;P07x2' -> {'P01': 1, 'P07': 2}."""
    out: dict[str, int] = {}
    if not isinstance(text, str):
        return out
    for part in text.split(";"):
        part = part.strip()
        if "x" in part:
            pid, qty = part.split("x", 1)
            try:
                out[pid.strip().upper()] = out.get(pid.strip().upper(), 0) + int(qty)
            except ValueError:
                continue
    return out


@lru_cache(maxsize=1)
def _stats() -> dict:
    """{('type', name) | ('segment', code): (n_activated, Counter(product -> n leads))}."""
    try:
        df = leads_df()
        act = df[df["outcome"] == "Activated"]
    except Exception:  # pragma: no cover - data missing
        return {}
    stats: dict = {}
    for row in act[["business_type", "segment", "bundle_products"]].itertuples(index=False):
        bundle = parse_bundle(row.bundle_products)
        seg = SEGMENT_LABEL_TO_CODE.get(str(row.segment).lower())
        for key in (("type", str(row.business_type)), ("segment", seg)):
            n, c = stats.get(key, (0, Counter()))
            c.update(bundle.keys())
            stats[key] = (n + 1, c)
    return stats


def peer_share(product_id: str, *, segment: str, business_type: str | None = None) -> tuple[float, int, str] | None:
    """-> (share 0..1, sample size, group label) using business type when n >= 20, else segment."""
    stats = _stats()
    if business_type and stats.get(("type", business_type), (0,))[0] >= MIN_SAMPLE:
        n, c = stats[("type", business_type)]
        label = f"{business_type.lower()} businesses"
    elif stats.get(("segment", segment), (0,))[0] >= MIN_SAMPLE:
        n, c = stats[("segment", segment)]
        label = GROUP_LABEL.get(segment, "businesses")
    else:
        return None
    return c.get(product_id, 0) / n, n, label


def peer_insight(product_ids: list[str], names: dict[str, str], *, segment: str,
                 business_type: str | None = None) -> str | None:
    best: tuple[float, str, str] | None = None
    for pid in product_ids:
        if pid in MOBILE:
            continue
        res = peer_share(pid, segment=segment, business_type=business_type)
        if res is None:
            continue
        share, _n, label = res
        if best is None or share > best[0]:
            best = (share, pid, label)
    if best is None or best[0] < 0.05:
        return None
    share, pid, label = best
    return f"{round(share * 100)}% of {label} like yours that joined Accel chose {names.get(pid, pid)}."
