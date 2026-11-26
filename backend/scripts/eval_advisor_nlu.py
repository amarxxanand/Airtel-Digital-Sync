"""Advisor NLU benchmark: slot extraction per provider and language on tests/fixtures/advisor_nlu_eval.json.

Usage (from backend/):
    .venv/bin/python -m scripts.eval_advisor_nlu [--providers none,local_nlu] [--check] [--publish] [--cache]
                                                 [--limit N] [--lang hi,ta] [--local-nlu-dir DIR] [--json]
    make advisor-eval ARGS="--providers none --check"

Each case mirrors one production turn: ``nlu.small_talk(text)`` -> empty prediction (no provider call), else
``dialog.extract_slots(text, expecting, provider, BusinessProfile())`` (deterministic pass -> provider gap fill ->
``nlu.merge``). The deterministic-only prediction (provider ``none``) is always computed: it is the reference for
``model_added`` hallucinations and for the gates. Writes var/ml/advisor_eval.json; ``--publish`` also writes the
committed snapshot data/ground_truth/advisor_eval.json that GET /api/v1/advisor/benchmark serves in Docker.
Unavailable providers are reported as ``{"status": "skipped", "skip_reason": ...}``, never faked.
Exit codes: 0 ok, 1 a gate failed (with --check), 2 usage error.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import json
import math
import os
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

SCHEMA_VERSION = 1
DEFAULT_FIXTURE = BACKEND_DIR / "tests" / "fixtures" / "advisor_nlu_eval.json"
SCALAR_SLOTS = ("business_type", "city", "employee_count", "num_sites", "monthly_budget_inr", "has_gstin",
                "has_udyam")
NUMBER_SLOTS = ("employee_count", "num_sites", "monthly_budget_inr")
SLOT_FIELDS = (*SCALAR_SLOTS, "needs")  # the fields scored (and checked empty for chatter rejection)
KNOWN_PROVIDERS = ("none", "local_nlu", "ollama", "gemini", "anthropic")
CACHED_PROVIDERS = ("ollama", "gemini", "anthropic")  # LLM responses recorded/replayed with --cache
ABSTAIN_CATEGORIES = ("abstain_chatter", "abstain_unstated")
BASE_LANGS = ("en", "hi", "mr", "gu", "pa", "bn", "ta", "te", "kn", "ml")
NUM_DIGITS = 4
P95_BUDGET_MS = 200.0
ARTIFACT_BUDGET_MB = 350.0
HALLUCINATION_BUDGET = 0.01
CITY_ADDED_PRECISION = 0.9  # cities the model fills must be right 9 times in 10 (tier and state drive eligibility)
EPS = 1e-9


def base_lang(lang: str) -> str:
    return lang.split("-")[0]


def r4(x: float | None) -> float | None:
    return None if x is None else round(float(x), NUM_DIGITS)


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(BACKEND_DIR.parent).as_posix()
    except ValueError:
        return str(path)


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------
def load_fixture(path: Path | str = DEFAULT_FIXTURE) -> dict[str, Any]:
    p = Path(path)
    raw = p.read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list):
        raise ValueError(f"{p}: not an advisor NLU eval fixture (no 'cases' list)")
    data["_path"] = p
    data["_sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def select_cases(cases: list[dict], langs: Iterable[str] | None = None, limit: int | None = None) -> list[dict]:
    out = list(cases)
    if langs:
        wanted = {x.strip() for x in langs if x.strip()}
        out = [c for c in out if c["lang"] in wanted]
    if limit is not None:
        out = out[: max(0, int(limit))]
    return out


def fixture_info(fx: dict[str, Any], cases: list[dict]) -> dict[str, Any]:
    n = len(cases)
    return {
        "path": _rel(fx["_path"]),
        "version": fx.get("version"),
        "cases": n,
        "total_cases": len(fx["cases"]),
        "sha256": fx["_sha256"],
        "languages": dict(sorted(Counter(c["lang"] for c in cases).items())),
        "categories": dict(sorted(Counter(c["category"] for c in cases).items())),
        "abstain_share": r4(sum(c["category"] in ABSTAIN_CATEGORIES for c in cases) / n) if n else None,
    }


# ---------------------------------------------------------------------------
# Matching (gold vs prediction)
# ---------------------------------------------------------------------------
def _norm_text(s: Any) -> str:
    return " ".join(str(s).strip().lower().split())


def canonical_city(name: Any) -> str | None:
    if name in (None, ""):
        return None
    from app.catalogue.segments import lookup_city

    hit = lookup_city(str(name))
    return hit["city"] if hit else _norm_text(name)


def number_matches(gold: Any, pred: Any) -> bool:
    if pred is None or gold is None or isinstance(pred, bool):
        return False
    try:
        p = float(pred)
    except (TypeError, ValueError):
        return False
    if isinstance(gold, (list, tuple)) and len(gold) == 2:
        lo, hi = sorted(float(v) for v in gold)
        return lo - EPS <= p <= hi + EPS
    try:
        return abs(float(gold) - p) < EPS
    except (TypeError, ValueError):
        return False


def canonical_business(pred: Any) -> str | None:
    """Canonical type a predicted business_type stands for. A canonical name itself (any case) counts first:
    classify_detail only knows the 35 dataset types, so it maps 'Restaurant', 'Gym' and 'IT services office'
    (the other canonical types in nlu_labels.BT_CANONICAL) to a segment without a type."""
    if pred in (None, ""):
        return None
    from app.advisor.nlu_labels import BT_CANONICAL
    from app.catalogue.segments import classify_detail

    key = str(pred).strip().lower()
    for name in BT_CANONICAL:
        if name.lower() == key:
            return name
    return classify_detail(str(pred))["business_type"]


def business_matches(gold: dict[str, Any], pred: Any) -> bool:
    """Gold canonical set -> canonical_business(pred) == canonical; else the segments must agree."""
    if pred in (None, "") or gold.get("business_type") in (None, ""):
        return False
    from app.catalogue.segments import classify_detail

    if gold.get("canonical"):
        return canonical_business(pred) == gold["canonical"]
    return classify_detail(str(pred))["segment"] == gold.get("segment")


def slot_matches(slot: str, gold: dict[str, Any], pred: Any) -> bool:
    """True when both are set and the prediction matches the gold value."""
    g = gold.get(slot)
    if g is None or pred is None:
        return False
    if slot == "business_type":
        return business_matches(gold, pred)
    if slot == "city":
        return canonical_city(pred) == canonical_city(g)
    if slot in NUMBER_SLOTS:
        return number_matches(g, pred)
    if slot in ("has_gstin", "has_udyam"):
        return isinstance(pred, bool) and pred is g
    return pred == g


def scalar_outcome(slot: str, gold: dict[str, Any], pred: Any) -> dict[str, int]:
    """Counts for one slot: TP = gold set & match; FP = pred set & no match; FN = gold set & no match;
    exact = both null or match."""
    g_set = gold.get(slot) is not None
    p_set = pred is not None
    ok = slot_matches(slot, gold, pred)
    return {"tp": int(ok), "fp": int(p_set and not ok), "fn": int(g_set and not ok),
            "exact": int(ok or (not g_set and not p_set))}


def needs_outcome(gold_needs: Iterable[str], pred_needs: Iterable[str]) -> dict[str, Any]:
    g, p = set(gold_needs or []), set(pred_needs or [])
    return {"tp": sorted(g & p), "fp": sorted(p - g), "fn": sorted(g - p), "exact": int(g == p)}


def prf(tp: int, fp: int, fn: int) -> dict[str, float | None]:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    if tp + fp + fn == 0:
        f1 = None
    else:
        f1 = 2 * tp / (2 * tp + fp + fn)
    return {"precision": r4(p), "recall": r4(r), "f1": r4(f1), "tp": tp, "fp": fp, "fn": fn}


def pred_slots(pred: dict[str, Any]) -> dict[str, Any]:
    """The scored view of a prediction: the 7 scalar slots + needs (null / [] when absent)."""
    out = {s: pred.get(s) for s in SCALAR_SLOTS}
    out["needs"] = sorted(set(pred.get("needs") or []))
    return out


def is_empty(pred: dict[str, Any]) -> bool:
    return all(pred.get(s) in (None, "", []) for s in SLOT_FIELDS)


# ---------------------------------------------------------------------------
# Bundle (deterministic recommender on the predicted vs the gold profile)
# ---------------------------------------------------------------------------
def _midpoint(v: Any) -> Any:
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return math.floor((float(v[0]) + float(v[1])) / 2 + 0.5)
    return v


def gold_profile_slots(gold: dict[str, Any]) -> dict[str, Any]:
    slots: dict[str, Any] = {}
    for s in SCALAR_SLOTS:
        if gold.get(s) is not None:
            slots[s] = _midpoint(gold[s])
    if gold.get("needs"):
        slots["needs"] = list(gold["needs"])
    if gold.get("segment"):
        slots["segment"] = gold["segment"]
    return slots


_REC_CACHE: dict[str, dict[str, Any]] = {}
_REC_LOCK = threading.Lock()


def bundle_signature(slots: dict[str, Any]) -> dict[str, Any]:
    """recommend(apply_slots(BusinessProfile(), slots)) -> {segment, lines, blocked} (cached per profile)."""
    from app.advisor.dialog import apply_slots
    from app.catalogue import service as catalogue_service
    from app.schemas.common import BusinessProfile

    clean = {k: v for k, v in slots.items() if not str(k).startswith("_")}
    profile = apply_slots(BusinessProfile(), clean)
    key = profile.model_dump_json()
    with _REC_LOCK:
        hit = _REC_CACHE.get(key)
    if hit is not None:
        return hit
    try:
        rec = catalogue_service.recommend(profile)
        sig = {"segment": rec.segment, "lines": sorted(ln.product_id for ln in rec.lines),
               "blocked": sorted({b.product_id for b in rec.blocked})}
    except Exception as exc:  # a profile the engine rejects is a mismatch, not a crash
        sig = {"segment": None, "lines": [], "blocked": [], "error": type(exc).__name__}
    with _REC_LOCK:
        _REC_CACHE[key] = sig
    return sig


def bundle_parity(pred_sig: dict[str, Any], gold_sig: dict[str, Any]) -> bool:
    return (pred_sig.get("segment") == gold_sig.get("segment") and pred_sig.get("lines") == gold_sig.get("lines")
            and pred_sig.get("blocked") == gold_sig.get("blocked") and "error" not in pred_sig)


def expect_holds(sig: dict[str, Any], expect: dict[str, Any]) -> bool:
    lines, blocked = set(sig.get("lines") or []), set(sig.get("blocked") or [])
    if expect.get("segment") and sig.get("segment") != expect["segment"]:
        return False
    return (all(p in lines for p in expect.get("must_include", []))
            and all(p not in lines for p in expect.get("must_exclude", []))
            and all(p in blocked for p in expect.get("must_block", [])))


# ---------------------------------------------------------------------------
# Providers: timing + record/replay wrapper
# ---------------------------------------------------------------------------
def cache_key(provider: str, model: str | None, system: str, text: str) -> str:
    blob = json.dumps([provider, model, system, text], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class LlmCache:
    """var/ml/llm_cache/<provider>.jsonl: one {"key","provider","model","ms","response"} line per recorded call."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.entries: dict[str, dict[str, Any]] = {}
        self.hits = self.misses = self.writes = 0
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                with contextlib.suppress(json.JSONDecodeError, AttributeError, TypeError):
                    row = json.loads(line)
                    if isinstance(row.get("response"), dict):
                        self.entries[row["key"]] = row

    def __len__(self) -> int:
        return len(self.entries)

    def get(self, key: str) -> dict[str, Any] | None:
        row = self.entries.get(key)
        if row is None:
            self.misses += 1
        else:
            self.hits += 1
        return row

    def put(self, key: str, provider: str, model: str | None, ms: float, response: dict[str, Any]) -> None:
        row = {"key": key, "provider": provider, "model": model, "ms": round(ms, 2), "response": response}
        self.entries[key] = row
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        self.writes += 1

    def stats(self) -> dict[str, Any]:
        return {"path": _rel(self.path), "entries": len(self.entries), "hits": self.hits, "misses": self.misses,
                "writes": self.writes}


class TimedProvider:
    """Wraps a provider: times every complete_json call and (optionally) records/replays responses.

    Looks like the wrapped provider to dialog.extract_slots (name, model, available, trusts_needs, ...)."""

    def __init__(self, inner: Any, cache: LlmCache | None = None, replay_only: bool = False) -> None:
        self.inner = inner
        self.name = getattr(inner, "name", "unknown")
        self.cache = cache
        self.replay_only = replay_only
        self.calls: list[dict[str, Any]] = []
        self._case_start = 0

    def __getattr__(self, item: str) -> Any:  # model, status, trusts_needs, predict, ...
        return getattr(self.inner, item)

    @property
    def model(self) -> str | None:
        return getattr(self.inner, "model", None)

    def available(self) -> bool:
        return True if self.replay_only else bool(self.inner.available())

    def begin_case(self) -> None:
        self._case_start = len(self.calls)

    def case_calls(self) -> list[dict[str, Any]]:
        return self.calls[self._case_start:]

    def complete_json(self, system: str, messages: list[dict[str, str]], json_schema: dict[str, Any],
                      timeout: float | None = None) -> dict[str, Any]:
        text = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
        key = cache_key(self.name, self.model, system, text) if self.cache is not None else None
        if self.cache is not None:
            row = self.cache.get(key)
            if row is not None:
                self.calls.append({"ms": float(row.get("ms") or 0.0), "cached": True, "error": None})
                return copy.deepcopy(row["response"])
            if self.replay_only:
                self.calls.append({"ms": 0.0, "cached": False, "error": "cache miss (replay only)"})
                raise RuntimeError("cache miss in replay-only mode")
        t0 = time.perf_counter()
        try:
            out = self.inner.complete_json(system, messages, json_schema, timeout)
        except Exception as exc:
            self.calls.append({"ms": (time.perf_counter() - t0) * 1000, "cached": False,
                               "error": type(exc).__name__})
            raise
        ms = (time.perf_counter() - t0) * 1000
        self.calls.append({"ms": ms, "cached": False, "error": None})
        if self.cache is not None and isinstance(out, dict):
            self.cache.put(key, self.name, self.model, ms, out)
        return out


def _rss_mb() -> float | None:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except OSError:
        return None
    return None


def default_local_nlu_dir() -> Path:
    from app.core.config import get_settings

    s = get_settings()
    return Path(s.local_nlu_dir) if s.local_nlu_dir else Path(s.var_dir) / "ml" / "nlu_onnx"


def _skip_reason(name: str, inner: Any) -> str:
    err = None
    with contextlib.suppress(Exception):
        err = inner.status().get("last_error")
    if name == "gemini":
        base = "no Gemini API key (GEMINI_API_KEY / UDYAM_GEMINI_API_KEY)"
    elif name == "anthropic":
        base = "no ANTHROPIC_API_KEY"
    elif name == "ollama":
        base = (f"Ollama not reachable at {getattr(inner, 'base_url', '?')} or model "
                f"{getattr(inner, 'model', '?')} not pulled")
    elif name == "local_nlu":
        d = getattr(inner, "model_dir", None)
        with contextlib.suppress(Exception):
            d = d or inner.status().get("model_dir")
        base = f"local_nlu model artifacts unavailable in {d or default_local_nlu_dir()}"
    else:
        base = f"{name} unavailable"
    msg = f"{base} ({err})" if err else base
    # The report is published to the judge console: no absolute host paths.
    for root in (str(BACKEND_DIR.parent) + os.sep, str(BACKEND_DIR.parent)):
        msg = msg.replace(root, "")
    return msg


def build_provider(name: str, local_nlu_dir: str | None = None, use_cache: bool = False,
                   cache_dir: Path | None = None) -> tuple[TimedProvider | None, str | None, dict[str, Any]]:
    """-> (wrapped provider or None, skip reason or None, extra info). ``none`` -> (None, None, {})."""
    info: dict[str, Any] = {}
    if name == "none":
        return None, None, info
    try:
        if name == "local_nlu":
            from app.advisor.llm.local_nlu import LocalNluProvider

            inner = LocalNluProvider(Path(local_nlu_dir)) if local_nlu_dir else LocalNluProvider()
        elif name == "ollama":
            from app.advisor.llm.ollama import OllamaProvider

            inner = OllamaProvider()
        elif name == "gemini":
            from app.advisor.llm.gemini import GeminiProvider

            inner = GeminiProvider()
        elif name == "anthropic":
            from app.advisor.llm.anthropic_api import AnthropicProvider

            inner = AnthropicProvider()
        else:
            return None, f"unknown provider {name!r}", info
    except ImportError as exc:
        return None, f"provider module not importable: {exc}", info
    except Exception as exc:
        return None, f"could not construct provider: {type(exc).__name__}: {exc}", info

    cache = None
    if use_cache and name in CACHED_PROVIDERS:
        from app.core.config import get_settings

        cache = LlmCache(Path(cache_dir or Path(get_settings().var_dir) / "ml" / "llm_cache") / f"{name}.jsonl")
    try:
        ok = bool(inner.available())
    except Exception as exc:
        ok, info["probe_error"] = False, type(exc).__name__
    replay_only = False
    if not ok:
        if cache is not None and len(cache):
            replay_only = True
        else:
            return None, _skip_reason(name, inner), info
    if name == "local_nlu":
        before = _rss_mb()
        try:
            if hasattr(inner, "warmup"):
                inner.warmup()
        except Exception as exc:
            return None, f"local_nlu warmup failed: {type(exc).__name__}: {exc}", info
        after = _rss_mb()
        if before is not None and after is not None:
            info["model_rss_mb"] = round(after - before, 1)
        with contextlib.suppress(Exception):
            st = inner.status()
            info["model_dir"] = _rel(Path(st["model_dir"])) if st.get("model_dir") else None
            info["threads"] = st.get("threads")
    wrapped = TimedProvider(inner, cache, replay_only)
    if replay_only:
        info["replay_only"] = True
    return wrapped, None, info


@contextlib.contextmanager
def active_provider(name: str):
    """Run as if UDYAM_LLM_PROVIDER were ``name`` (dialog._trust_needs also looks at the setting)."""
    from app.core.config import get_settings

    s = get_settings()
    old = s.llm_provider
    try:
        with contextlib.suppress(Exception):
            object.__setattr__(s, "llm_provider", name)
        yield
    finally:
        with contextlib.suppress(Exception):
            object.__setattr__(s, "llm_provider", old)


def run_provider(name: str, provider: TimedProvider | None, cases: list[dict]) -> tuple[list[dict], bool]:
    """Mirror one production turn per case -> (rows, trust_needs)."""
    from app.advisor import dialog, nlu
    from app.schemas.common import BusinessProfile

    rows: list[dict] = []
    with active_provider(name):
        trust = bool(dialog._trust_needs(provider)) if provider is not None else False
        for c in cases:
            if provider is not None:
                provider.begin_case()
            t0 = time.perf_counter()
            chat = nlu.small_talk(c["text"])
            if chat:
                pred, used = {}, False
            else:
                pred, used = dialog.extract_slots(c["text"], c.get("expecting") or [], provider, BusinessProfile())
            turn_ms = (time.perf_counter() - t0) * 1000
            calls = provider.case_calls() if provider is not None else []
            rows.append({
                "id": c["id"], "small_talk": chat, "llm_used": bool(used), "raw": pred, "turn_ms": turn_ms,
                "provider_ms": sum(x["ms"] for x in calls) if calls else None,
                "provider_calls": len(calls), "provider_errors": sum(1 for x in calls if x["error"]),
                "cached_calls": sum(1 for x in calls if x["cached"]),
            })
    return rows, trust


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def percentile(values: list[float], q: float) -> float | None:
    """Linear-interpolated percentile (q in 0..100); None for no values."""
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0]
    pos = (len(xs) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def latency_stats(values: list[float | None]) -> dict[str, Any]:
    xs = [v for v in values if v is not None]
    return {"n": len(xs), "p50": r4(percentile(xs, 50)), "p95": r4(percentile(xs, 95)),
            "mean": r4(statistics.fmean(xs)) if xs else None, "max": r4(max(xs)) if xs else None}


def score_case(case: dict, row: dict, ref_row: dict | None, gold_sig: dict[str, Any]) -> dict[str, Any]:
    """Everything one prediction contributes to the metrics, plus its per-case ok flags."""
    gold = case["gold"]
    raw = row["raw"]
    pred = pred_slots(raw)
    ref = pred_slots(ref_row["raw"]) if ref_row is not None else pred
    scalars = {s: scalar_outcome(s, gold, pred[s]) for s in SCALAR_SLOTS}
    needs = needs_outcome(gold.get("needs") or [], pred["needs"])
    sig = bundle_signature(raw)
    parity = bundle_parity(sig, gold_sig)
    expect = case.get("bundle")
    expect_ok = expect_holds(sig, expect) if expect else None
    from app.catalogue.segments import classify_detail

    pred_seg = classify_detail(str(pred["business_type"]))["segment"] if pred["business_type"] else None
    gold_needs_empty = not (gold.get("needs") or [])
    added_needs = sorted(set(pred["needs"]) - set(ref["needs"]))
    hall = {
        "has_gstin": {"eligible": gold.get("has_gstin") is None, "pred": pred["has_gstin"] is not None,
                      "added": pred["has_gstin"] is not None and ref["has_gstin"] is None},
        "has_udyam": {"eligible": gold.get("has_udyam") is None, "pred": pred["has_udyam"] is not None,
                      "added": pred["has_udyam"] is not None and ref["has_udyam"] is None},
        "needs": {"eligible": gold_needs_empty, "pred": bool(pred["needs"]), "added": bool(added_needs)},
    }
    # A city the model filled that the deterministic pass did not: right, or a hallucination (an unknown town
    # mapped to a similar-sounding catalogue city changes tier and state, so product availability).
    city_added = None
    if pred["city"] is not None and ref["city"] is None:
        city_added = slot_matches("city", gold, pred["city"])
    ok = {s: bool(scalars[s]["exact"]) for s in SCALAR_SLOTS}
    ok["needs"] = bool(needs["exact"])
    ok["all"] = all(ok.values())
    ok["bundle_parity"] = parity
    if expect_ok is not None:
        ok["expect"] = expect_ok
    chatter = case["category"] == "abstain_chatter"
    if chatter:
        ok["chatter_rejected"] = is_empty(pred)
    return {
        "case": case, "row": row, "pred": pred, "scalars": scalars, "needs": needs, "sig": sig, "parity": parity,
        "expect_ok": expect_ok, "pred_seg": pred_seg, "hall": hall, "added_needs": added_needs, "ok": ok,
        "chatter": chatter, "city_added": city_added,
    }


def aggregate(scored: list[dict], full: bool = True) -> dict[str, Any]:
    """Metrics over a list of score_case() results. full=False -> the compact per-group view."""
    n = len(scored)
    if n == 0:
        return {"cases": 0}
    slot_counts = {s: Counter() for s in SCALAR_SLOTS}
    tag_counts: dict[str, Counter] = defaultdict(Counter)
    for x in scored:
        for s in SCALAR_SLOTS:
            slot_counts[s].update(x["scalars"][s])
        for kind in ("tp", "fp", "fn"):
            for tag in x["needs"][kind]:
                tag_counts[tag][kind] += 1
    n_tp = sum(c["tp"] for c in tag_counts.values())
    n_fp = sum(c["fp"] for c in tag_counts.values())
    n_fn = sum(c["fn"] for c in tag_counts.values())
    pooled = (sum(slot_counts[s]["tp"] for s in SCALAR_SLOTS) + n_tp,
              sum(slot_counts[s]["fp"] for s in SCALAR_SLOTS) + n_fp,
              sum(slot_counts[s]["fn"] for s in SCALAR_SLOTS) + n_fn)
    slot_micro = prf(*pooled)
    needs_micro = prf(n_tp, n_fp, n_fn)
    parity = [x["parity"] for x in scored]
    stated = [x["parity"] for x in scored if gold_profile_slots(x["case"]["gold"])]
    expects = [x["expect_ok"] for x in scored if x["expect_ok"] is not None]
    turn = [x["row"]["turn_ms"] for x in scored]
    prov = [x["row"]["provider_ms"] for x in scored]
    out: dict[str, Any] = {
        "cases": n,
        "slot_micro_f1": slot_micro["f1"],
        "needs_micro_f1": needs_micro["f1"],
        "bundle_parity": r4(sum(parity) / n),
        "expect_rate": r4(sum(expects) / len(expects)) if expects else None,
        "latency_ms": {"turn": latency_stats(turn), "provider": latency_stats(prov)},
    }
    if not full:
        lat = out.pop("latency_ms")
        out.update({"turn_p50_ms": lat["turn"]["p50"], "turn_p95_ms": lat["turn"]["p95"],
                    "provider_p50_ms": lat["provider"]["p50"], "provider_p95_ms": lat["provider"]["p95"]})
        return out

    slots = {}
    for s in SCALAR_SLOTS:
        c = slot_counts[s]
        slots[s] = {**prf(c["tp"], c["fp"], c["fn"]), "exact": r4(c["exact"] / n)}
    tags_seen = sorted(tag_counts)
    per_tag = {t: prf(tag_counts[t]["tp"], tag_counts[t]["fp"], tag_counts[t]["fn"]) for t in tags_seen}
    macro = [per_tag[t]["f1"] for t in tags_seen if per_tag[t]["f1"] is not None]
    det = Counter()
    seg_hits = seg_n = 0
    for x in scored:
        g_set = x["case"]["gold"].get("business_type") is not None
        p_set = x["pred"]["business_type"] is not None
        det.update({"tp": int(g_set and p_set), "fp": int(p_set and not g_set), "fn": int(g_set and not p_set)})
        if x["case"]["gold"].get("segment"):
            seg_n += 1
            seg_hits += int(x["pred_seg"] == x["case"]["gold"]["segment"])
    hall = {}
    for f in ("has_gstin", "has_udyam", "needs"):
        elig = [x["hall"][f] for x in scored if x["hall"][f]["eligible"]]
        k = len(elig)
        hall[f] = {"n": k, "rate": r4(sum(h["pred"] for h in elig) / k) if k else None,
                   "model_added": r4(sum(h["added"] for h in elig) / k) if k else None,
                   "count": sum(h["pred"] for h in elig), "added_count": sum(h["added"] for h in elig)}
    chatter = [x["ok"]["chatter_rejected"] for x in scored if x["chatter"]]
    cities = [x["city_added"] for x in scored if x["city_added"] is not None]
    oov = [x for x in scored if "oov" in (x["case"].get("tags") or [])]
    oov_m = aggregate(oov, full=False) if oov else {"cases": 0}
    oov_pooled = _pooled_prf(oov)
    rows = [x["row"] for x in scored]
    out.update({
        "slot_micro": slot_micro,
        "slots": slots,
        "business": {"detection": prf(det["tp"], det["fp"], det["fn"]),
                     "segment_acc": r4(seg_hits / seg_n) if seg_n else None, "segment_n": seg_n},
        "needs": {"micro": needs_micro, "macro_f1": r4(statistics.fmean(macro)) if macro else None,
                  "exact_set_rate": r4(sum(x["needs"]["exact"] for x in scored) / n),
                  "tags_seen": len(tags_seen), "per_tag": per_tag},
        "oov": {"cases": oov_m.get("cases", 0), "slot_micro": oov_pooled, "slot_micro_f1": oov_pooled["f1"],
                "bundle_parity": oov_m.get("bundle_parity")},
        "hallucination": hall,
        "city_added": {"n": len(cities), "right": sum(cities), "wrong": len(cities) - sum(cities),
                       "precision": r4(sum(cities) / len(cities)) if cities else None},
        "chatter_rejection": {"n": len(chatter), "rejected": sum(chatter),
                              "rate": r4(sum(chatter) / len(chatter)) if chatter else None},
        "bundle": {"parity": r4(sum(parity) / n), "n": n,
                   "parity_stated": r4(sum(stated) / len(stated)) if stated else None, "n_stated": len(stated),
                   "expect_rate": out["expect_rate"], "n_expect": len(expects)},
        "exact_all_rate": r4(sum(x["ok"]["all"] for x in scored) / n),
        "turns": {"small_talk": sum(1 for r in rows if r["small_talk"]),
                  "llm_used": sum(1 for r in rows if r["llm_used"]),
                  "provider_calls": sum(r["provider_calls"] for r in rows),
                  "provider_errors": sum(r["provider_errors"] for r in rows),
                  "cached_calls": sum(r["cached_calls"] for r in rows)},
    })
    return out


def _pooled_prf(scored: list[dict]) -> dict[str, Any]:
    tp = fp = fn = 0
    for x in scored:
        for s in SCALAR_SLOTS:
            tp += x["scalars"][s]["tp"]
            fp += x["scalars"][s]["fp"]
            fn += x["scalars"][s]["fn"]
        tp += len(x["needs"]["tp"])
        fp += len(x["needs"]["fp"])
        fn += len(x["needs"]["fn"])
    return prf(tp, fp, fn)


def _group(scored: list[dict], key) -> dict[str, Any]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for x in scored:
        groups[key(x["case"])].append(x)
    return {k: aggregate(v, full=False) for k, v in sorted(groups.items())}


def score_provider(cases: list[dict], rows: list[dict], ref_rows: list[dict] | None,
                   gold_sigs: dict[str, dict]) -> tuple[dict[str, Any], list[dict]]:
    ref_by_id = {r["id"]: r for r in (ref_rows or [])}
    scored = [score_case(c, r, ref_by_id.get(c["id"]), gold_sigs[c["id"]]) for c, r in zip(cases, rows)]
    metrics = aggregate(scored)
    metrics["by_lang"] = _group(scored, lambda c: c["lang"])
    metrics["by_base_lang"] = _group(scored, lambda c: base_lang(c["lang"]))
    metrics["by_category"] = _group(scored, lambda c: c["category"])
    return metrics, scored


# ---------------------------------------------------------------------------
# Report + gates
# ---------------------------------------------------------------------------
def case_rows(cases: list[dict], gold_sigs: dict[str, dict], scored_by_provider: dict[str, list[dict]]) -> list[dict]:
    out = []
    for i, c in enumerate(cases):
        preds = {}
        for name, scored in scored_by_provider.items():
            x = scored[i]
            r = x["row"]
            p: dict[str, Any] = {"slots": x["pred"], "ok": x["ok"], "turn_ms": r4(r["turn_ms"]),
                                 "provider_ms": r4(r["provider_ms"]), "llm_used": r["llm_used"]}
            if r["small_talk"]:
                p["small_talk"] = r["small_talk"]
            if not x["parity"]:
                p["bundle"] = x["sig"]
            if x["added_needs"]:
                p["added_needs"] = x["added_needs"]
            if r["provider_errors"]:
                p["provider_errors"] = r["provider_errors"]
            preds[name] = p
        row = {"id": c["id"], "lang": c["lang"], "category": c["category"], "tags": c.get("tags") or [],
               "expecting": c.get("expecting") or [], "text": c["text"], "gold": c["gold"],
               "gold_bundle": gold_sigs[c["id"]], "pred": preds}
        if c.get("bundle"):
            row["expect"] = c["bundle"]
        out.append(row)
    return out


def artifact_mb(model_dir: Path | None) -> float | None:
    if model_dir is None:
        return None
    d = Path(model_dir)
    if not (d / "model.onnx").exists():
        return None
    total = sum((d / f).stat().st_size for f in ("model.onnx", "tokenizer.json", "nlu_model_card.json")
                if (d / f).exists())
    return round(total / (1024 * 1024), 2)


def _get(d: dict, dotted: str) -> Any:
    cur: Any = d
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


HIGHER_BETTER = ("slot_micro_f1", "oov.slot_micro_f1", "needs.micro.f1", "bundle.parity", "bundle.expect_rate",
                 "chatter_rejection.rate")
LOWER_BETTER = ("hallucination.has_gstin.rate", "hallucination.has_udyam.rate", "hallucination.needs.rate")


def _gate(ok: bool | None, detail: str) -> dict[str, Any]:
    return {"pass": ok, "detail": detail}


def compute_gates(report: dict[str, Any], snapshot: dict[str, Any] | None, subset: bool,
                  stale_snapshot_fails: bool = True) -> dict[str, Any]:
    """SPEC 8 gates. pass = True/False when evaluated, None when not applicable (never fails --check).

    A snapshot published from a different fixture fails none_no_regression (``stale_snapshot_fails``): otherwise
    any fixture edit would silently switch the CI regression guard off. A --publish run passes False, since it is
    the run that refreshes the snapshot."""
    gates: dict[str, Any] = {}
    provs = report["providers"]
    none = provs.get("none") or {}

    # none must not regress below the published snapshot
    snap_none = ((snapshot or {}).get("providers") or {}).get("none") or {}
    if snapshot is None:
        gates["none_no_regression"] = _gate(None, "no published snapshot to compare with")
    elif subset:
        gates["none_no_regression"] = _gate(None, "subset run (--limit/--lang): not compared with the snapshot")
    elif (snapshot.get("fixture") or {}).get("sha256") != report["fixture"]["sha256"]:
        gates["none_no_regression"] = (
            _gate(False, "snapshot is stale: the fixture changed since it was published; re-run with --publish")
            if stale_snapshot_fails else _gate(None, "fixture changed since the snapshot: being republished"))
    elif snap_none.get("status") != "ok":
        gates["none_no_regression"] = _gate(None, "snapshot has no none results")
    else:
        bad = []
        for k in HIGHER_BETTER:
            a, b = _get(none, k), _get(snap_none, k)
            if a is not None and b is not None and a < b - EPS:
                bad.append(f"{k} {a} < {b}")
        for k in LOWER_BETTER:
            a, b = _get(none, k), _get(snap_none, k)
            if a is not None and b is not None and a > b + EPS:
                bad.append(f"{k} {a} > {b}")
        gates["none_no_regression"] = _gate(not bad, "; ".join(bad) or
                                            f"matches or beats the snapshot of {snapshot.get('generated_at')}")

    loc = provs.get("local_nlu") or {}
    names = ("local_nlu_oov_f1", "local_nlu_bundle_parity", "local_nlu_bundle_parity_per_lang",
             "local_nlu_model_added", "local_nlu_hallucination", "local_nlu_chatter_rejection",
             "local_nlu_provider_p95", "local_nlu_artifact_size", "local_nlu_city_added_precision")
    if loc.get("status") != "ok" or none.get("status") != "ok":
        why = "local_nlu skipped (see providers.local_nlu.skip_reason)" if loc else "local_nlu not requested"
        for g in names:
            gates[g] = _gate(None, f"not evaluated: {why}")
        return gates

    a, b = loc["oov"]["slot_micro_f1"], none["oov"]["slot_micro_f1"]
    gates["local_nlu_oov_f1"] = _gate(a is not None and b is not None and a > b,
                                      f"OOV slot micro-F1 local_nlu {a} vs none {b} (must be >)")
    a, b = loc["bundle"]["parity"], none["bundle"]["parity"]
    gates["local_nlu_bundle_parity"] = _gate(a > b, f"bundle parity local_nlu {a} vs none {b} (must be >)")
    worse = []
    for lang, m in none["by_base_lang"].items():
        lm = loc["by_base_lang"].get(lang) or {}
        if lm.get("bundle_parity") is None or lm["bundle_parity"] < m["bundle_parity"] - EPS:
            worse.append(f"{lang} {lm.get('bundle_parity')} < {m['bundle_parity']}")
    gates["local_nlu_bundle_parity_per_lang"] = _gate(
        not worse, "; ".join(worse) or "bundle parity >= none in every base language")
    added_bad, e2e_bad = [], []
    for f in ("has_gstin", "has_udyam", "needs"):
        h, hn = loc["hallucination"][f], none["hallucination"][f]
        if h["model_added"] is not None and h["model_added"] > HALLUCINATION_BUDGET + EPS:
            added_bad.append(f"{f} {h['model_added']}")
        limit = max(HALLUCINATION_BUDGET, hn["rate"] or 0.0)
        if h["rate"] is not None and h["rate"] > limit + EPS:
            e2e_bad.append(f"{f} {h['rate']} > {r4(limit)}")
    gates["local_nlu_model_added"] = _gate(not added_bad, ("model-added hallucination over 1%: " +
                                                           ", ".join(added_bad)) if added_bad else
                                           "model-added hallucination <= 1% for gst, udyam, needs")
    gates["local_nlu_hallucination"] = _gate(not e2e_bad, ("end-to-end hallucination over max(1%, none): " +
                                                           ", ".join(e2e_bad)) if e2e_bad else
                                             "end-to-end hallucination <= max(1%, none) for gst, udyam, needs")
    cr = loc["chatter_rejection"]
    gates["local_nlu_chatter_rejection"] = _gate(cr["rate"] is not None and cr["rate"] >= 1.0 - EPS,
                                                 f"chatter rejected {cr['rejected']}/{cr['n']} (must be all)")
    p95 = loc["latency_ms"]["provider"]["p95"]
    gates["local_nlu_provider_p95"] = _gate(p95 is not None and p95 <= P95_BUDGET_MS,
                                            f"provider p95 {p95} ms (budget {P95_BUDGET_MS:.0f} ms)")
    ca = loc.get("city_added") or {}
    gates["local_nlu_city_added_precision"] = _gate(
        not ca.get("n") or ca["precision"] >= CITY_ADDED_PRECISION - EPS,
        f"cities the model added: {ca.get('right', 0)} right, {ca.get('wrong', 0)} wrong "
        f"(precision must be >= {CITY_ADDED_PRECISION})")
    mb = (report.get("resources") or {}).get("artifact_mb")
    gates["local_nlu_artifact_size"] = _gate(mb is not None and mb <= ARTIFACT_BUDGET_MB,
                                             f"artifact {mb} MB (budget {ARTIFACT_BUDGET_MB:.0f} MB)")
    return gates


def evaluate(fx: dict[str, Any], cases: list[dict], providers: list[str], *, local_nlu_dir: str | None = None,
             use_cache: bool = False, cache_dir: Path | None = None, snapshot: dict[str, Any] | None = None,
             subset: bool = False, injected: dict[str, Any] | None = None,
             stale_snapshot_fails: bool = True) -> dict[str, Any]:
    """Run every provider over ``cases`` and build the report. ``injected`` = {name: provider} (tests)."""
    order = ["none", *[p for p in providers if p != "none"]]
    gold_sigs = {c["id"]: bundle_signature(gold_profile_slots(c["gold"])) for c in cases}
    report_providers: dict[str, Any] = {}
    scored_by: dict[str, list[dict]] = {}
    ref_rows: list[dict] | None = None
    resources: dict[str, Any] = {"artifact_mb": None, "model_rss_mb": None}
    for name in order:
        info: dict[str, Any] = {}
        if injected and name in injected:
            inner = injected[name]
            prov = inner if isinstance(inner, TimedProvider) else TimedProvider(inner)
            reason = None
        else:
            prov, reason, info = build_provider(name, local_nlu_dir, use_cache, cache_dir)
        if reason:
            report_providers[name] = {"status": "skipped", "skip_reason": reason}
            continue
        started = time.perf_counter()
        rows, trust = run_provider(name, prov, cases)
        if name == "none":
            ref_rows = rows
        metrics, scored = score_provider(cases, rows, ref_rows, gold_sigs)
        entry: dict[str, Any] = {"status": "ok", "model": getattr(prov, "model", None) if prov else None,
                                 "trust_needs": trust, "wall_s": r4(time.perf_counter() - started), **info}
        if prov is not None and prov.cache is not None:
            entry["cache"] = prov.cache.stats()
        entry.update(metrics)
        report_providers[name] = entry
        scored_by[name] = scored
        if name == "local_nlu":
            resources["model_rss_mb"] = info.get("model_rss_mb")
            d = None
            with contextlib.suppress(Exception):
                d = prov.status().get("model_dir")
            resources["artifact_mb"] = artifact_mb(Path(d) if d else Path(local_nlu_dir or default_local_nlu_dir()))
            with contextlib.suppress(Exception):
                card = json.loads((Path(d or local_nlu_dir or default_local_nlu_dir()) / "nlu_model_card.json")
                                  .read_text(encoding="utf-8"))
                resources["card_rss_mb"] = card.get("rss_mb")
                resources["card_latency"] = card.get("latency")
    if resources["artifact_mb"] is None:
        with contextlib.suppress(Exception):
            resources["artifact_mb"] = artifact_mb(Path(local_nlu_dir) if local_nlu_dir else default_local_nlu_dir())
    report = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fixture": fixture_info(fx, cases),
        "subset": subset,
        "definitions": {
            "slot_micro_f1": "pooled TP/FP/FN over business_type, city, employee_count, num_sites, "
                             "monthly_budget_inr, has_gstin, has_udyam and need tags",
            "business_type": "match = canonical type of pred (a canonical name itself, else "
                             "classify_detail(pred).business_type) == gold canonical, or (canonical null) "
                             "classify_detail(pred).segment == gold segment",
            "hallucination": "rate = share of gold-null cases (gold [] for needs) with a predicted value; "
                             "model_added = same, counting only values absent from the deterministic (none) "
                             "prediction",
            "chatter_rejection": "abstain_chatter cases whose prediction is entirely null/[]",
            "bundle_parity": "recommend() on the predicted profile vs the gold profile (gold segment set, ranges at "
                             "the midpoint): same segment, line ids and blocked ids; over all cases",
            "expect_rate": "cases with a bundle expectation where segment/must_include/must_exclude/must_block hold",
            "latency": "turn = small_talk + extract_slots; provider = complete_json calls only (cached calls "
                       "replay their recorded latency); ms",
        },
        "providers": report_providers,
        "resources": resources,
    }
    report["gates"] = compute_gates(report, snapshot, subset, stale_snapshot_fails=stale_snapshot_fails)
    report["cases"] = case_rows(cases, gold_sigs, scored_by)
    return report


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def _f(v: Any, pct: bool = False) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if pct:
        return f"{100 * v:.1f}%"
    if isinstance(v, float):
        return f"{v:.3f}" if v < 10 else f"{v:.1f}"
    return str(v)


def format_summary(report: dict[str, Any]) -> str:
    fx = report["fixture"]
    lines = [f"Advisor NLU benchmark  {fx['cases']} cases  fixture {fx['path']} sha256 {fx['sha256'][:12]}  "
             f"abstain {_f(fx['abstain_share'], True)}"]
    hdr = (f"{'provider':<10} {'slotF1':>7} {'oovF1':>7} {'parity':>7} {'expect':>7} {'hal.gst':>8} "
           f"{'hal.udy':>8} {'hal.need':>8} {'chatter':>8} {'p50ms':>8} {'p95ms':>8}  notes")
    lines += [hdr, "-" * len(hdr)]
    provs = report["providers"]
    for name, m in provs.items():
        if m.get("status") != "ok":
            lines.append(f"{name:<10} skipped: {m.get('skip_reason')}")
            continue
        h = m["hallucination"]
        lat = m["latency_ms"]["provider"] if m["latency_ms"]["provider"]["n"] else m["latency_ms"]["turn"]
        which = "provider" if m["latency_ms"]["provider"]["n"] else "turn"
        added = "/".join(_f(h[f]["model_added"], True) for f in ("has_gstin", "has_udyam", "needs"))
        ca = m.get("city_added") or {}
        notes = f"latency={which}" + (f"  model_added={added}  city_added={ca.get('right', 0)}ok/"
                                      f"{ca.get('wrong', 0)}bad" if name != "none" else "")
        lines.append(
            f"{name:<10} {_f(m['slot_micro_f1']):>7} {_f(m['oov']['slot_micro_f1']):>7} "
            f"{_f(m['bundle']['parity'], True):>7} {_f(m['bundle']['expect_rate'], True):>7} "
            f"{_f(h['has_gstin']['rate'], True):>8} {_f(h['has_udyam']['rate'], True):>8} "
            f"{_f(h['needs']['rate'], True):>8} {_f(m['chatter_rejection']['rate'], True):>8} "
            f"{_f(lat['p50']):>8} {_f(lat['p95']):>8}  {notes}")
    ok_names = [n for n, m in provs.items() if m.get("status") == "ok"]
    if ok_names:
        langs = sorted({lg for n in ok_names for lg in provs[n]["by_base_lang"]},
                       key=lambda x: BASE_LANGS.index(x) if x in BASE_LANGS else 99)
        lines += ["", "Bundle parity / slot micro-F1 per base language"]
        hdr2 = f"{'lang':<6} {'n':>4} " + " ".join(f"{n + ' parity':>17} {n + ' F1':>13}" for n in ok_names)
        lines += [hdr2, "-" * len(hdr2)]
        for lg in langs:
            first = provs[ok_names[0]]["by_base_lang"].get(lg, {})
            cells = []
            for n in ok_names:
                g = provs[n]["by_base_lang"].get(lg, {})
                cells.append(f"{_f(g.get('bundle_parity'), True):>17} {_f(g.get('slot_micro_f1')):>13}")
            lines.append(f"{lg:<6} {first.get('cases', 0):>4} " + " ".join(cells))
    lines += ["", "Gates"]
    for g, v in report["gates"].items():
        mark = {True: "PASS", False: "FAIL", None: "n/a "}[v["pass"]]
        lines.append(f"  {mark} {g}: {v['detail']}")
    return "\n".join(lines)


def write_json(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def snapshot_path() -> Path:
    from app.core.config import get_settings

    return Path(get_settings().data_dir) / "ground_truth" / "advisor_eval.json"


def default_out() -> Path:
    from app.core.config import get_settings

    return Path(get_settings().var_dir) / "ml" / "advisor_eval.json"


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def failed_gates(report: dict[str, Any]) -> list[str]:
    return [g for g, v in (report.get("gates") or {}).items() if v.get("pass") is False]


def exit_code(report: dict[str, Any], check: bool) -> int:
    """--check: 1 when an evaluated gate failed (pass is False); gates that were not evaluated (None) never fail."""
    return 1 if check and failed_gates(report) else 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python -m scripts.eval_advisor_nlu", description=__doc__.split("\n")[0])
    ap.add_argument("--providers", default=None,
                    help="comma list of none,local_nlu,ollama,gemini,anthropic (default: none,local_nlu); "
                         "none is always evaluated as the deterministic reference")
    ap.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    ap.add_argument("--out", default=None, help="report path (default: var/ml/advisor_eval.json)")
    ap.add_argument("--publish", action="store_true",
                    help="also write the committed snapshot data/ground_truth/advisor_eval.json")
    ap.add_argument("--check", action="store_true", help="exit 1 when an evaluated gate fails")
    ap.add_argument("--force-publish", action="store_true",
                    help="with --publish: write the snapshot even when an evaluated gate fails")
    ap.add_argument("--cache", action="store_true",
                    help="record/replay LLM responses in var/ml/llm_cache/<provider>.jsonl")
    ap.add_argument("--limit", type=int, default=None, help="first N cases only")
    ap.add_argument("--lang", default=None, help="comma list of language variants (e.g. hi,hi-Latn,ta)")
    ap.add_argument("--local-nlu-dir", default=None, help="local_nlu model dir (default: settings / var/ml/nlu_onnx)")
    ap.add_argument("--json", action="store_true", help="print the report JSON (without cases) instead of the table")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    providers = [p.strip() for p in (args.providers or "none,local_nlu").split(",") if p.strip()]
    unknown = [p for p in providers if p not in KNOWN_PROVIDERS]
    if unknown:
        print(f"unknown provider(s): {', '.join(unknown)} (known: {', '.join(KNOWN_PROVIDERS)})", file=sys.stderr)
        return 2
    subset = args.limit is not None or bool(args.lang)
    if args.publish and subset:
        print("--publish needs the full fixture (drop --limit/--lang)", file=sys.stderr)
        return 2
    try:
        fx = load_fixture(args.fixture)
    except (OSError, ValueError) as exc:
        print(f"cannot load fixture: {exc}", file=sys.stderr)
        return 2
    cases = select_cases(fx["cases"], args.lang.split(",") if args.lang else None, args.limit)
    if not cases:
        print("no cases selected", file=sys.stderr)
        return 2
    snap_path = snapshot_path()
    snapshot = read_json(snap_path)  # read before --publish overwrites it
    report = evaluate(fx, cases, providers, local_nlu_dir=args.local_nlu_dir, use_cache=args.cache,
                      snapshot=snapshot, subset=subset, stale_snapshot_fails=not args.publish)
    out = Path(args.out) if args.out else default_out()
    write_json(out, report)
    published = False
    if args.publish:
        if failed_gates(report) and not args.force_publish:
            print(f"not publishing: gate(s) failed ({', '.join(failed_gates(report))}); fix them or pass "
                  "--force-publish", file=sys.stderr)
        else:
            write_json(snap_path, report)
            published = True
    if args.json:
        print(json.dumps({k: v for k, v in report.items() if k != "cases"}, ensure_ascii=False, indent=1))
    else:
        print(format_summary(report))
        print(f"\nreport: {out}" + (f"\nsnapshot: {snap_path}" if published else ""))
    code = exit_code(report, args.check or (args.publish and not published))
    if code:
        print(f"gate(s) failed: {', '.join(failed_gates(report))}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
