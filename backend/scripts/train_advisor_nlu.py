"""Fine-tune, calibrate, export and quantise the on-host advisor NLU model (``local_nlu``).

Pipeline (each stage can be re-run on its own with ``--stages``):

  train      intfloat/multilingual-e5-small -> masked mean pooling -> dropout -> one Linear per head
             (heads and widths: ``nlu_labels.ONNX_OUTPUTS``). Best epoch by validation loss.
             -> var/ml/nlu_build/best.pt, train_log.json
  calibrate  thresholds tuned on the validation split only (SPEC 3/4), test-split metrics per head,
             lexical-OOV business subset, trust_needs. -> var/ml/nlu_build/calibration.json, *_probs.npz
  export     torch.onnx.export (opset 17, dynamic batch/sequence) -> nlu_build/model_fp32.onnx, checked against
             torch; onnxruntime dynamic INT8 quantisation -> nlu_onnx/model.onnx (+ tokenizer.json), decision
             agreement vs torch on the validation texts, INT8 test metrics. -> nlu_build/export_checks.json
  bench      fresh CPU process (1 thread, app venv): p50/p95 latency over 300 test texts + VmRSS after load.
  card       nlu_onnx/nlu_model_card.json (+ committed copy docs/nlu/nlu_model_card.json).

Run with the training venv (torch + CUDA): ``.venv-train/bin/python scripts/train_advisor_nlu.py [--quick]``.
The production image never installs requirements-train.txt; it only ships the three files in nlu_onnx/.

DPDP: the model is trained only on the synthetic template dataset written by scripts/build_nlu_dataset.py
(no customer messages, KYC documents, registry rows, leads or other personal data).

Module-level imports are stdlib + numpy only (the pure helpers are unit-tested in the app venv, which has no
torch); torch / transformers / onnx imports live inside the functions that need them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import random
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.advisor import nlu_labels as L  # noqa: E402

REPO_APP = BACKEND.parent  # udyam-digital/
DATASET_DIR = BACKEND / "var" / "ml" / "nlu_dataset"
BUILD_DIR = BACKEND / "var" / "ml" / "nlu_build"
ONNX_DIR = BACKEND / "var" / "ml" / "nlu_onnx"
DOCS_CARD = REPO_APP / "docs" / "nlu" / "nlu_model_card.json"
APP_PYTHON = BACKEND / ".venv" / "bin" / "python"

BASE_MODEL = "intfloat/multilingual-e5-small"
BASE_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODEL_NAME = "udyam-nlu-me5s-int8"
MODEL_VERSION = "1.1"  # + ".<dataset sha prefix>" per build (see build_card)
OPSET = 17
SEED = 13

HEADS: tuple[str, ...] = tuple(L.ONNX_OUTPUTS)
NEED_INDEX = {t: i for i, t in enumerate(L.NEED_LABELS)}
BT_INDEX = {t: i for i, t in enumerate(L.BT_LABELS)}
CITY_INDEX = {t: i for i, t in enumerate(L.CITY_LABELS)}
REG_INDEX = {t: i for i, t in enumerate(L.REG_LABELS)}
CITY_NONE = CITY_INDEX["none"]
REG_UNKNOWN = REG_INDEX["unknown"]
BT_CANONICAL_MASK = np.array([lab in set(L.BT_CANONICAL) for lab in L.BT_LABELS], dtype=bool)
IGNORE = -100

DEFAULT_HPARAMS: dict[str, Any] = {
    "epochs": 6, "batch_size": 32, "lr_encoder": 5e-5, "lr_heads": 1e-3, "weight_decay": 0.01,
    "warmup_ratio": 0.06, "dropout": 0.1, "standardise": True, "max_grad_norm": 1.0, "bucket_mult": 50,
    "loss_weights": {"needs": 1.0, "biz": 1.0, "bt": 1.0, "gst": 1.0, "udyam": 1.0, "city": 1.0},
    "max_length": L.MAX_LENGTH, "text_prefix": L.TEXT_PREFIX, "seed": SEED,
}

# Calibration constraints (SPEC 3 / task brief). All tuned on the validation split.
CAL = {
    "needs_max_fp_on_empty": 0.005, "needs_floor": 0.5,
    "biz_max_pos_on_neg": 0.01,
    "bt_min_canonical_precision": 0.95,
    "reg_max_nonnull_on_unknown": 0.005,
    "city_min_precision": 0.98,
    "floor": 0.5,
}
TRUST_MAX_FP_ON_EMPTY = 0.01
TRUST_MIN_PRECISION = 0.9


def threshold_grid(floor: float = 0.5) -> np.ndarray:
    """Candidate thresholds in ascending order, dense near 1 (where tight FP constraints land)."""
    coarse = np.round(np.arange(0.05, 0.95, 0.01), 4)
    fine = np.round(np.arange(0.95, 0.999, 0.002), 4)
    tail = np.array([0.999, 0.9995, 0.9999])
    g = np.unique(np.concatenate([coarse, fine, tail]))
    return g[g >= floor - 1e-9]


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def load_jsonl(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                out.append(json.loads(line))
                if limit and len(out) >= limit:
                    break
    return out


def reg_index(value: bool | None) -> int:
    return REG_INDEX["unknown" if value is None else ("true" if value else "false")]


def encode_labels(labels: dict[str, Any]) -> dict[str, Any]:
    """Dataset labels (SPEC 7) -> per-head training targets. Raises KeyError on a label outside the spec."""
    needs = np.zeros(len(L.NEED_LABELS), dtype=np.float32)
    for t in labels.get("needs") or []:
        needs[NEED_INDEX[t]] = 1.0
    business = labels.get("business")
    city = labels.get("city")
    return {
        "needs": needs,
        "biz": 1.0 if business else 0.0,
        "bt": BT_INDEX[business] if business else IGNORE,
        "gst": reg_index(labels.get("has_gstin")),
        "udyam": reg_index(labels.get("has_udyam")),
        "city": CITY_INDEX[city] if city else CITY_NONE,
    }


def stack_targets(examples: Sequence[dict[str, Any]]) -> dict[str, np.ndarray]:
    enc = [encode_labels(ex["labels"]) for ex in examples]
    return {
        "needs": np.stack([e["needs"] for e in enc]) if enc else np.zeros((0, len(L.NEED_LABELS)), np.float32),
        "biz": np.array([e["biz"] for e in enc], dtype=np.float32),
        "bt": np.array([e["bt"] for e in enc], dtype=np.int64),
        "gst": np.array([e["gst"] for e in enc], dtype=np.int64),
        "udyam": np.array([e["udyam"] for e in enc], dtype=np.int64),
        "city": np.array([e["city"] for e in enc], dtype=np.int64),
    }


def bucket_batches(lengths: Sequence[int], batch_size: int, rng: random.Random | None,
                   bucket_mult: int = 50) -> list[list[int]]:
    """Length-bucketed batches: shuffle, sort by length inside chunks of batch_size*bucket_mult, cut batches,
    shuffle the batch order. ``rng=None`` -> deterministic, fully length-sorted (evaluation)."""
    idx = list(range(len(lengths)))
    if rng is None:
        idx.sort(key=lambda i: (lengths[i], i))
        return [idx[i:i + batch_size] for i in range(0, len(idx), batch_size)]
    rng.shuffle(idx)
    chunk = max(batch_size, batch_size * bucket_mult)
    batches: list[list[int]] = []
    for c in range(0, len(idx), chunk):
        part = sorted(idx[c:c + chunk], key=lambda i: lengths[i])
        batches.extend(part[i:i + batch_size] for i in range(0, len(part), batch_size))
    rng.shuffle(batches)
    return batches


# ---------------------------------------------------------------------------
# Vocabulary restriction (RSS budget)
# ---------------------------------------------------------------------------
# The full XLM-R Unigram tokenizer (250,002 pieces) costs ~290 MB RSS in tokenizers 0.23 on its own, which breaks
# the 400 MB model budget. The product serves Latin-script English/Hinglish and 9 Indic scripts, so we keep only the
# pieces made entirely of those characters (plus punctuation, symbols users type, emoji) and slice the embedding
# matrix to match. Removing pieces never changes the Viterbi segmentation of a text whose best segmentation only
# uses kept pieces, so in-script text tokenises exactly as with the base tokenizer (verified in the export stage).
KEEP_RANGES: tuple[tuple[int, int, str], ...] = (
    (0x0020, 0x007E, "Basic Latin"), (0x00A0, 0x00FF, "Latin-1 Supplement"),
    (0x0900, 0x097F, "Devanagari"), (0x0980, 0x09FF, "Bengali"), (0x0A00, 0x0A7F, "Gurmukhi"),
    (0x0A80, 0x0AFF, "Gujarati"), (0x0B80, 0x0BFF, "Tamil"), (0x0C00, 0x0C7F, "Telugu"),
    (0x0C80, 0x0CFF, "Kannada"), (0x0D00, 0x0D7F, "Malayalam"), (0x1CD0, 0x1CFF, "Vedic Extensions"),
    (0xA8E0, 0xA8FF, "Devanagari Extended"), (0x2000, 0x206F, "General Punctuation (incl. ZWJ/ZWNJ)"),
    (0x20A0, 0x20CF, "Currency Symbols (incl. Rupee)"), (0x2100, 0x214F, "Letterlike Symbols"),
    (0x2190, 0x21FF, "Arrows"), (0x2580, 0x259F, "Block Elements (incl. SentencePiece U+2581)"),
    (0x2600, 0x27BF, "Misc Symbols + Dingbats"), (0x1F300, 0x1FAFF, "Emoji"), (0xFE00, 0xFE0F, "Variation Selectors"),
)
_KEEP_SORTED = tuple((a, b) for a, b, _ in KEEP_RANGES)


def _char_kept(ch: str) -> bool:
    o = ord(ch)
    return any(a <= o <= b for a, b in _KEEP_SORTED)


def select_vocab(pieces: Sequence[str], special_ids: Iterable[int]) -> list[int]:
    """Ids of the pieces to keep, ascending: special tokens always, others when every character is kept."""
    special = set(special_ids)
    return [i for i, p in enumerate(pieces) if i in special or (p and all(_char_kept(c) for c in p))]


def prune_tokenizer_json(tok: dict[str, Any], keep: Sequence[int]) -> dict[str, Any]:
    """A Unigram tokenizer.json restricted to ``keep`` (old ids, ascending); ids are renumbered densely.
    Updates unk_id, added_tokens and the post-processor's special-token ids."""
    if tok["model"]["type"] != "Unigram":
        raise ValueError("only Unigram tokenizers are supported")
    keep = list(keep)
    if keep != sorted(set(keep)):
        raise ValueError("keep must be ascending and unique")
    remap = {old: new for new, old in enumerate(keep)}
    out = json.loads(json.dumps(tok))
    vocab = tok["model"]["vocab"]
    out["model"]["vocab"] = [vocab[i] for i in keep]
    unk = tok["model"].get("unk_id")
    if unk is not None:
        if unk not in remap:
            raise ValueError("unk token must be kept")
        out["model"]["unk_id"] = remap[unk]
    for at in out.get("added_tokens", []):
        if at["id"] not in remap:
            raise ValueError(f"added token {at['content']!r} must be kept")
        at["id"] = remap[at["id"]]

    def fix(node: Any) -> None:
        if isinstance(node, dict):
            if "special_tokens" in node and isinstance(node["special_tokens"], dict):
                for st in node["special_tokens"].values():
                    st["ids"] = [remap[i] for i in st.get("ids", [])]
            for k in ("sep", "cls"):
                if isinstance(node.get(k), list) and len(node[k]) == 2 and isinstance(node[k][1], int):
                    node[k] = [node[k][0], remap[node[k][1]]]
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)
    fix(out.get("post_processor"))
    out["truncation"] = None
    out["padding"] = None
    return out


def build_pruned_tokenizer(src: Path, dst: Path) -> list[int]:
    """Write the restricted tokenizer.json to ``dst``; return the kept old ids (for slicing embeddings)."""
    tok = json.loads(src.read_text(encoding="utf-8"))
    special = [at["id"] for at in tok.get("added_tokens", [])]
    if tok["model"].get("unk_id") is not None:
        special.append(tok["model"]["unk_id"])
    keep = select_vocab([p for p, _ in tok["model"]["vocab"]], special)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(prune_tokenizer_json(tok, keep), ensure_ascii=False), encoding="utf-8")
    return keep


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Probabilities, decisions, thresholds (numpy only)
# ---------------------------------------------------------------------------
def sigmoid(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    return 1.0 / (1.0 + np.exp(-np.clip(x, -60, 60)))


def softmax(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    z = x - x.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


def logits_to_probs(logits: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    return {
        "needs": sigmoid(logits["needs"]).astype(np.float32),
        "biz": sigmoid(np.asarray(logits["biz"]).reshape(-1)).astype(np.float32),
        "bt": softmax(logits["bt"]).astype(np.float32),
        "gst": softmax(logits["gst"]).astype(np.float32),
        "udyam": softmax(logits["udyam"]).astype(np.float32),
        "city": softmax(logits["city"]).astype(np.float32),
    }


def f1(tp: float, fp: float, fn: float) -> float:
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def prf(tp: float, fp: float, fn: float) -> dict[str, float]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1(tp, fp, fn), 4),
            "tp": int(tp), "fp": int(fp), "fn": int(fn)}


def tune_needs_thresholds(probs: np.ndarray, gold: np.ndarray, *, max_fp_on_empty: float = 0.005,
                          floor: float = 0.5, grid: np.ndarray | None = None) -> dict[str, float]:
    """Per tag: the threshold maximising that tag's F1 subject to firing on <= max_fp_on_empty of the examples
    whose gold needs are []. Then, while the share of gold-[] examples with ANY predicted need exceeds the same
    budget, raise the threshold of the tag responsible for most of those firings to its next candidate."""
    grid = threshold_grid(floor) if grid is None else grid
    gold = gold.astype(bool)
    empty = ~gold.any(axis=1)
    n_empty = max(int(empty.sum()), 1)
    thr = np.full(probs.shape[1], grid[-1], dtype=np.float64)
    for j in range(probs.shape[1]):
        p, y = probs[:, j], gold[:, j]
        best = (-1.0, grid[-1])
        for t in grid:
            pred = p >= t
            if (pred & empty).sum() / n_empty > max_fp_on_empty:
                continue
            score = f1((pred & y).sum(), (pred & ~y).sum(), (~pred & y).sum())
            if score > best[0] + 1e-12:
                best = (score, t)
        thr[j] = best[1]
    for _ in range(probs.shape[1] * len(grid)):
        fired = probs >= thr[None, :]
        any_fp = fired[empty].any(axis=1)
        if any_fp.sum() / n_empty <= max_fp_on_empty:
            break
        counts = fired[empty][any_fp].sum(axis=0)
        j = int(np.argmax(counts))
        higher = grid[grid > thr[j] + 1e-12]
        if not len(higher):
            break
        thr[j] = higher[0]
    return {t: float(thr[i]) for i, t in enumerate(L.NEED_LABELS)}


def tune_biz_threshold(p: np.ndarray, y: np.ndarray, *, max_pos_on_neg: float = 0.01,
                       grid: np.ndarray | None = None) -> float:
    """Maximise biz F1 subject to predicting 'business stated' on <= max_pos_on_neg of the negatives."""
    grid = threshold_grid(CAL["floor"]) if grid is None else grid
    y = np.asarray(y).astype(bool)
    neg = max(int((~y).sum()), 1)
    best = (-1.0, float(grid[-1]))
    for t in grid:
        pred = p >= t
        if (pred & ~y).sum() / neg > max_pos_on_neg:
            continue
        score = f1((pred & y).sum(), (pred & ~y).sum(), (~pred & y).sum())
        if score > best[0] + 1e-12:
            best = (score, float(t))
    return best[1]


def _canonical_hits(bt_probs: np.ndarray, gold_bt: np.ndarray, t: float) -> tuple[int, int]:
    k = bt_probs.argmax(axis=1)
    pk = bt_probs[np.arange(len(k)), k]
    sel = BT_CANONICAL_MASK[k] & (pk >= t)
    return int((sel & (k == gold_bt)).sum()), int(sel.sum())


def tune_bt_threshold(bt_probs: np.ndarray, gold_bt: np.ndarray, *, min_precision: float = 0.95,
                      grid: np.ndarray | None = None) -> float:
    """Lowest threshold at which canonical outputs (argmax canonical and p >= t) are >= min_precision correct.
    Evaluated on examples with a gold business (and, upstream, a firing biz head)."""
    grid = threshold_grid(CAL["floor"]) if grid is None else grid
    for t in grid:
        hit, n = _canonical_hits(bt_probs, gold_bt, float(t))
        if n and hit / n >= min_precision:
            return float(t)
    return float(grid[-1])


def tune_reg_threshold(probs: np.ndarray, gold: np.ndarray, *, max_nonnull_on_unknown: float = 0.005,
                       grid: np.ndarray | None = None) -> float:
    """Lowest threshold with <= max_nonnull_on_unknown non-null predictions on gold-unknown examples."""
    grid = threshold_grid(CAL["floor"]) if grid is None else grid
    unk = gold == REG_UNKNOWN
    n_unk = max(int(unk.sum()), 1)
    k = probs.argmax(axis=1)
    pk = probs[np.arange(len(k)), k]
    for t in grid:
        nonnull = (k != REG_UNKNOWN) & (pk >= t)
        if (nonnull & unk).sum() / n_unk <= max_nonnull_on_unknown:
            return float(t)
    return float(grid[-1])


def tune_city_threshold(probs: np.ndarray, gold: np.ndarray, *, min_precision: float = 0.98,
                        grid: np.ndarray | None = None) -> float:
    """Lowest threshold at which predicted (non-'none') cities are >= min_precision correct."""
    grid = threshold_grid(CAL["floor"]) if grid is None else grid
    k = probs.argmax(axis=1)
    pk = probs[np.arange(len(k)), k]
    for t in grid:
        pred = (k != CITY_NONE) & (pk >= t)
        n = int(pred.sum())
        if n and (pred & (k == gold)).sum() / n >= min_precision:
            return float(t)
    return float(grid[-1])


def calibrate(probs: dict[str, np.ndarray], targets: dict[str, np.ndarray]) -> dict[str, Any]:
    """All thresholds of the card, from validation-split probabilities."""
    needs = tune_needs_thresholds(probs["needs"], targets["needs"],
                                  max_fp_on_empty=CAL["needs_max_fp_on_empty"], floor=CAL["needs_floor"])
    biz = tune_biz_threshold(probs["biz"], targets["biz"], max_pos_on_neg=CAL["biz_max_pos_on_neg"])
    has_bt = (targets["bt"] != IGNORE) & (probs["biz"] >= biz)
    if not has_bt.any():
        has_bt = targets["bt"] != IGNORE
    bt = tune_bt_threshold(probs["bt"][has_bt], targets["bt"][has_bt],
                           min_precision=CAL["bt_min_canonical_precision"])
    gst = tune_reg_threshold(probs["gst"], targets["gst"], max_nonnull_on_unknown=CAL["reg_max_nonnull_on_unknown"])
    udyam = tune_reg_threshold(probs["udyam"], targets["udyam"],
                               max_nonnull_on_unknown=CAL["reg_max_nonnull_on_unknown"])
    city = tune_city_threshold(probs["city"], targets["city"], min_precision=CAL["city_min_precision"])
    return {"needs": needs, "biz": biz, "bt": bt, "gst": gst, "udyam": udyam, "city": city}


def decide(probs: dict[str, np.ndarray], thresholds: dict[str, Any]) -> dict[str, np.ndarray]:
    """Thresholded decisions per head, mirroring the runtime decode (SPEC 4) minus the phrase reuse:
    needs: bool [N,20]; biz: bool [N]; bt: label index, -1 = null, or -2 - segment index for a segment fallback;
    gst/udyam: REG index (unknown = null); city: CITY index (none = null)."""
    nthr = np.array([thresholds["needs"][t] for t in L.NEED_LABELS])
    needs = probs["needs"] >= nthr[None, :]
    biz = probs["biz"] >= thresholds["biz"]
    k = probs["bt"].argmax(axis=1)
    pk = probs["bt"][np.arange(len(k)), k]
    canon = BT_CANONICAL_MASK[k] & (pk >= thresholds["bt"])
    seg_idx = np.array([L.SEGMENTS.index(L.SEGMENT_OF[L.BT_LABELS[i]]) for i in k], dtype=np.int64) \
        if len(k) else np.zeros(0, np.int64)
    bt = np.where(~biz, -1, np.where(canon, k, -2 - seg_idx))
    out = {"needs": needs, "biz": biz, "bt": bt}
    for head, null in (("gst", REG_UNKNOWN), ("udyam", REG_UNKNOWN), ("city", CITY_NONE)):
        kk = probs[head].argmax(axis=1)
        pp = probs[head][np.arange(len(kk)), kk]
        out[head] = np.where((kk != null) & (pp >= thresholds[head]), kk, null)
    return out


def _seg_of_index(i: int) -> str:
    return L.SEGMENT_OF[L.BT_LABELS[i]]


def head_metrics(probs: dict[str, np.ndarray], targets: dict[str, np.ndarray],
                 thresholds: dict[str, Any]) -> dict[str, Any]:
    """Decoded per-head metrics (what the runtime would output) for one split."""
    d = decide(probs, thresholds)
    gold_needs = targets["needs"].astype(bool)
    empty = ~gold_needs.any(axis=1)
    pn = d["needs"]
    needs = prf((pn & gold_needs).sum(), (pn & ~gold_needs).sum(), (~pn & gold_needs).sum())
    per_tag = {}
    f1s = []
    for j, t in enumerate(L.NEED_LABELS):
        tp, fp, fn = (pn[:, j] & gold_needs[:, j]).sum(), (pn[:, j] & ~gold_needs[:, j]).sum(), \
            (~pn[:, j] & gold_needs[:, j]).sum()
        per_tag[t] = prf(tp, fp, fn)
        if gold_needs[:, j].any():
            f1s.append(f1(tp, fp, fn))
    needs.update({
        "macro_f1": round(float(np.mean(f1s)), 4) if f1s else 0.0,
        "exact_set": round(float((pn == gold_needs).all(axis=1).mean()), 4) if len(pn) else 0.0,
        "fp_rate_on_empty": round(float(pn[empty].any(axis=1).mean()), 4) if empty.any() else 0.0,
        "n_empty": int(empty.sum()), "per_tag": per_tag,
    })

    gb = targets["biz"].astype(bool)
    biz = prf((d["biz"] & gb).sum(), (d["biz"] & ~gb).sum(), (~d["biz"] & gb).sum())
    biz["pos_rate_on_neg"] = round(float(d["biz"][~gb].mean()), 4) if (~gb).any() else 0.0

    has = targets["bt"] != IGNORE
    gbt = targets["bt"]
    k = probs["bt"].argmax(axis=1)
    bt: dict[str, Any] = {"n": int(has.sum())}
    if has.any():
        gold_seg = np.array([_seg_of_index(i) for i in gbt[has]])
        pred_seg = np.array([_seg_of_index(i) for i in k[has]])
        dec = d["bt"][has]
        canon = dec >= 0
        fired = dec != -1
        gold_canon = BT_CANONICAL_MASK[gbt[has]]
        bt.update({
            "argmax_acc": round(float((k[has] == gbt[has]).mean()), 4),
            "segment_acc": round(float((pred_seg == gold_seg).mean()), 4),
            "canonical_coverage": round(float(canon[gold_canon].mean()), 4) if gold_canon.any() else 0.0,
            "canonical_precision": round(float((dec[canon] == gbt[has][canon]).mean()), 4) if canon.any() else 0.0,
            # end-to-end: correct canonical, or (for a non-canonical or fallback output) the right segment
            "decoded_acc": round(float(np.mean([
                (dv == g) if dv >= 0 else (dv <= -2 and L.SEGMENTS[-2 - dv] == L.SEGMENT_OF[L.BT_LABELS[g]]
                                           and not BT_CANONICAL_MASK[g])
                for dv, g in zip(dec, gbt[has])])), 4),
            "detected": round(float(fired.mean()), 4),
        })
    out = {"needs": needs, "biz": biz, "bt": bt}
    for head, null in (("gst", REG_UNKNOWN), ("udyam", REG_UNKNOWN), ("city", CITY_NONE)):
        g, p = targets[head], d[head]
        tp = ((p != null) & (p == g)).sum()
        fp = ((p != null) & (p != g)).sum()
        fn = ((g != null) & (p != g)).sum()
        m = prf(tp, fp, fn)
        m["exact"] = round(float((p == g).mean()), 4) if len(g) else 0.0
        unk = g == null
        m["nonnull_rate_on_null"] = round(float((p[unk] != null).mean()), 4) if unk.any() else 0.0
        out[head] = m
    return out


def trust_needs_from(metrics: dict[str, Any]) -> bool:
    """SPEC 3: test-split FP rate of needs on gold-[] examples <= 1% AND micro precision >= 0.9."""
    n = metrics["needs"]
    return bool(n["fp_rate_on_empty"] <= TRUST_MAX_FP_ON_EMPTY and n["precision"] >= TRUST_MIN_PRECISION)


def decision_agreement(a: dict[str, np.ndarray], b: dict[str, np.ndarray],
                       thresholds: dict[str, Any]) -> dict[str, float]:
    """Share of examples whose thresholded decision is identical per head (needs: the whole set)."""
    da, db = decide(a, thresholds), decide(b, thresholds)
    out = {}
    for h in HEADS:
        x, y = da[h], db[h]
        same = (x == y).all(axis=1) if x.ndim == 2 else (x == y)
        out[h] = round(float(same.mean()), 4) if len(same) else 1.0
    return out


def subset(probs: dict[str, np.ndarray], targets: dict[str, np.ndarray], mask: np.ndarray):
    return {k: v[mask] for k, v in probs.items()}, {k: v[mask] for k, v in targets.items()}


# ---------------------------------------------------------------------------
# Lexical-OOV business subset of the test split
# ---------------------------------------------------------------------------
def held_out_phrases() -> dict[str, dict[str, list[str]]]:
    """{lang tag: {bt label: [held-out phrase (leak-normalised)]}} rebuilt from the dataset builder."""
    from scripts import build_nlu_dataset as B
    out: dict[str, dict[str, list[str]]] = {}
    codes = [p.stem[len("lang_"):] for p in sorted((BACKEND / "scripts" / "nlu_data").glob("lang_*.py"))]
    mods, _ = B.load_modules(codes, allow_invalid=True)
    for mod in mods:
        ld = B.LangData(mod)
        out[ld.tag] = {b: [B.leak_norm(p) for p in ps if B.leak_norm(p)] for b, ps in ld.bt_held.items() if ps}
    return out


def oov_mask(examples: Sequence[dict[str, Any]], held: dict[str, dict[str, list[str]]]) -> np.ndarray:
    """True for examples whose text contains a held-out business phrase of its gold business label
    (matched on the builder's leak-normalised text; typo-augmented hits are missed, so this is a lower bound)."""
    from scripts import build_nlu_dataset as B
    mask = np.zeros(len(examples), dtype=bool)
    for i, ex in enumerate(examples):
        b = ex["labels"].get("business")
        if not b:
            continue
        phrases = held.get(ex["lang"], {}).get(_unchain(b), []) + held.get(ex["lang"], {}).get(b, [])
        if phrases:
            t = " " + B.leak_norm(ex["text"]) + " "
            mask[i] = any(p in t for p in phrases)
    return mask


def _unchain(label: str) -> str:
    for base, chain in L.CHAIN_OF.items():
        if chain == label:
            return base
    return label


# ---------------------------------------------------------------------------
# Card (pure)
# ---------------------------------------------------------------------------
def dataset_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    files = manifest.get("files", {})
    return {
        "generator_version": manifest.get("generator_version"),
        "seed": manifest.get("seed"),
        "label_spec_hash": manifest.get("label_spec_hash"),
        "sizes": {Path(name).stem: info.get("lines") for name, info in sorted(files.items())},
        "sizes_by_lang": manifest.get("by_lang"),
        "sha256": {name: info.get("sha256") for name, info in sorted(files.items())},
        "abstain_share": (manifest.get("abstain") or {}).get("share"),
        "lexical_holdout_pct": (manifest.get("lexical_holdout") or {}).get("pct"),
        "leak_drops": (manifest.get("leak_drops") or {}).get("total"),
        "distill": manifest.get("distill"),
    }


DPDP_STATEMENT = ("Trained only on synthetic, hand-written template text generated by scripts/build_nlu_dataset.py "
                  "(no teacher paraphrases in this build). No customer messages, KYC documents, registry rows, lead "
                  "records or other personal data (PII) were used for training, calibration or evaluation.")


def dpdp_statement(manifest: dict[str, Any]) -> str:
    """The data-provenance line, true to the dataset: names the teacher when --distill paraphrases are present."""
    d = manifest.get("distill") or {}
    if not d or not (d.get("kept") or d.get("added") or d.get("examples")):
        return DPDP_STATEMENT
    teacher = d.get("teacher") or "an LLM teacher"
    model = f" ({d['model']})" if d.get("model") else ""
    return ("Trained on synthetic, hand-written template text generated by scripts/build_nlu_dataset.py plus "
            f"paraphrases of those synthetic templates written by {teacher}{model} (--distill); the teacher only "
            "ever saw the synthetic templates. No customer messages, KYC documents, registry rows, lead records or "
            "other personal data (PII) were used for training, calibration or evaluation.")


def _rel(path: Any) -> str:
    """A path relative to backend/ for the card (no developer home directories in a committed/deployed file)."""
    try:
        return str(Path(str(path)).absolute().relative_to(BACKEND))
    except (ValueError, OSError):
        return Path(str(path)).name


def build_card(*, thresholds: dict[str, Any], metrics: dict[str, Any], trust_needs: bool,
               manifest: dict[str, Any], training: dict[str, Any], quantization: dict[str, Any],
               files: dict[str, Any], latency: dict[str, Any] | None, rss_mb: float | None,
               export_checks: dict[str, Any] | None = None, created_at: str | None = None) -> dict[str, Any]:
    """Assemble nlu_model_card.json (SPEC 3). Validates the thresholds against the label spec."""
    spec = L.label_spec()
    missing = [t for t in L.NEED_LABELS if t not in thresholds.get("needs", {})]
    if missing:
        raise ValueError(f"needs thresholds missing for {missing}")
    for h in ("biz", "bt", "gst", "udyam", "city"):
        if not isinstance(thresholds.get(h), (int, float)):
            raise ValueError(f"threshold {h} missing")
    ds = dataset_summary(manifest)
    if ds.get("label_spec_hash") and ds["label_spec_hash"] != L.label_spec_hash(spec):
        raise ValueError("dataset was built with another label spec")
    return {
        "model_name": MODEL_NAME,
        "version": f"{MODEL_VERSION}.{(ds.get('sha256') or {}).get('train.jsonl', '')[:8] or 'dev'}",
        "created_at": created_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "base_model": BASE_MODEL,
        "base_revision": BASE_REVISION,
        "architecture": "XLM-R encoder (multilingual-e5-small, 12 layers, 384-d) -> attention-masked mean pooling "
                        "-> dropout -> one Linear per head",
        "inputs": list(L.ONNX_INPUTS),
        "outputs": dict(L.ONNX_OUTPUTS),
        "max_length": L.MAX_LENGTH,
        "text_prefix": L.TEXT_PREFIX,
        "labels": spec,
        "label_spec_hash": L.label_spec_hash(spec),
        "thresholds": {"needs": {t: round(float(thresholds["needs"][t]), 4) for t in L.NEED_LABELS},
                       **{h: round(float(thresholds[h]), 4) for h in ("biz", "bt", "gst", "udyam", "city")}},
        "calibration": {"split": "val", **CAL},
        "trust_needs": bool(trust_needs),
        "trust_needs_rule": f"test split: needs FP rate on gold-[] <= {TRUST_MAX_FP_ON_EMPTY} and micro precision "
                            f">= {TRUST_MIN_PRECISION} (INT8 model)",
        "metrics": metrics,
        "dataset": ds,
        "training": training,
        "quantization": quantization,
        "export_checks": export_checks or {},
        "files": files,
        "latency": latency or {},
        "rss_mb": rss_mb,
        "dpdp": dpdp_statement(manifest),
    }


def lib_versions(names: Iterable[str]) -> dict[str, str]:
    from importlib import metadata
    out = {"python": platform.python_version()}
    for n in names:
        try:
            out[n] = metadata.version(n)
        except metadata.PackageNotFoundError:
            pass
    return out


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        BUILD_DIR.mkdir(parents=True, exist_ok=True)
        with (BUILD_DIR / "train.log").open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Torch: model, data, training
# ---------------------------------------------------------------------------
def model_path() -> str:
    """Local snapshot of the pinned base revision (no network needed when cached)."""
    from huggingface_hub import snapshot_download
    patterns = ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json",
                "special_tokens_map.json", "sentencepiece.bpe.model"]
    try:
        return snapshot_download(BASE_MODEL, revision=BASE_REVISION, allow_patterns=patterns, local_files_only=True)
    except Exception:
        return snapshot_download(BASE_MODEL, revision=BASE_REVISION, allow_patterns=patterns)


def build_model(dropout: float = 0.1, attn: str = "sdpa", keep: Sequence[int] | None = None):
    """Base encoder (+ word embeddings sliced to the kept vocabulary) and the six heads."""
    import torch
    from torch import nn
    from transformers import AutoModel

    class NluModel(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.encoder = AutoModel.from_pretrained(model_path(), attn_implementation=attn,
                                                     add_pooling_layer=False)
            if keep is not None:
                old = self.encoder.get_input_embeddings()
                idx = torch.tensor(list(keep), dtype=torch.long)
                pad = self.encoder.config.pad_token_id
                new = nn.Embedding(len(idx), old.embedding_dim,
                                   padding_idx=int((idx == pad).nonzero()[0, 0]) if pad is not None else None)
                with torch.no_grad():
                    new.weight.copy_(old.weight[idx])
                self.encoder.set_input_embeddings(new)
                self.encoder.config.vocab_size = len(idx)
            hidden = self.encoder.config.hidden_size
            self.dropout = nn.Dropout(dropout)
            self.heads = nn.ModuleDict({h: nn.Linear(hidden, w) for h, w in L.ONNX_OUTPUTS.items()})
            # Fixed (non-trained) feature standardisation of the pooled vector. e5 sentence vectors are highly
            # anisotropic; without it the heads cannot pick up low-variance directions (city / need identity).
            # It is an affine map, folded exactly into the head Linears before export (fold_standardisation).
            self.register_buffer("feat_mean", torch.zeros(hidden))
            self.register_buffer("feat_std", torch.ones(hidden))

        def pool(self, input_ids, attention_mask):
            out = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
            m = attention_mask.unsqueeze(-1).to(out.dtype)
            return (out * m).sum(dim=1) / m.sum(dim=1).clamp(min=1e-6)

        def forward(self, input_ids, attention_mask):
            pooled = (self.pool(input_ids, attention_mask) - self.feat_mean) / self.feat_std
            pooled = self.dropout(pooled)
            return tuple(self.heads[h](pooled) for h in HEADS)

    torch.manual_seed(SEED)
    return NluModel()


def init_standardisation(model, ids: Sequence[list[int]], pad_id: int, device, n: int = 4000) -> dict[str, float]:
    """Set feat_mean / feat_std from pooled features of the (frozen, initial) encoder on n training texts."""
    import torch
    model.eval()
    sub = ids[:n]
    feats = []
    with torch.inference_mode():
        for batch in bucket_batches([len(x) for x in sub], 64, None):
            x, m = collate(sub, batch, pad_id, device)
            feats.append(model.pool(x, m).float())
    f = torch.cat(feats)
    model.feat_mean.copy_(f.mean(0))
    model.feat_std.copy_(f.std(0).clamp(min=1e-4))
    model.train()
    cos = torch.nn.functional.cosine_similarity(f[: n // 2], f[n // 2: 2 * (n // 2)]).mean().item()
    return {"n": len(sub), "mean_abs_mean": round(float(f.mean(0).abs().mean()), 4),
            "mean_std": round(float(f.std(0).mean()), 4), "mean_pair_cosine": round(cos, 4)}


def fold_standardisation(model) -> None:
    """heads(W, b) o ((x - mu) / sigma)  ==  heads(W / sigma, b - (W / sigma) mu) o x  -> buffers become identity."""
    import torch
    with torch.no_grad():
        mu, sd = model.feat_mean.clone(), model.feat_std.clone()
        for head in model.heads.values():
            w = head.weight / sd[None, :]
            head.bias.copy_(head.bias - w @ mu)
            head.weight.copy_(w)
        model.feat_mean.zero_()
        model.feat_std.fill_(1.0)


class Tok:
    """The runtime tokenizer (tokenizers.Tokenizer from tokenizer.json), used for training too."""

    def __init__(self, path: Path) -> None:
        from tokenizers import Tokenizer
        self.path = path
        self.tk = Tokenizer.from_file(str(path))
        self.tk.no_padding()
        self.tk.enable_truncation(max_length=L.MAX_LENGTH)
        self.pad_token_id = self.tk.token_to_id("<pad>")


def ensure_vocab() -> list[int]:
    """Build (once) the restricted tokenizer + kept-id list in BUILD_DIR."""
    keep_file = BUILD_DIR / "vocab_keep.json"
    if keep_file.exists() and (BUILD_DIR / "tokenizer.json").exists():
        return json.loads(keep_file.read_text())
    keep = build_pruned_tokenizer(Path(model_path()) / "tokenizer.json", BUILD_DIR / "tokenizer.json")
    write_json(keep_file, keep)
    log(f"restricted vocabulary: kept {len(keep)} pieces -> {BUILD_DIR / 'tokenizer.json'}")
    return keep


def load_tokenizer() -> Tok:
    ensure_vocab()
    return Tok(BUILD_DIR / "tokenizer.json")


def tokenize(tok: Tok, texts: Sequence[str]) -> list[list[int]]:
    return [e.ids for e in tok.tk.encode_batch([L.TEXT_PREFIX + t for t in texts])]


def collate(ids: Sequence[list[int]], batch: Sequence[int], pad_id: int, device):
    import torch
    width = max(len(ids[i]) for i in batch)
    x = torch.full((len(batch), width), pad_id, dtype=torch.long)
    m = torch.zeros((len(batch), width), dtype=torch.long)
    for r, i in enumerate(batch):
        x[r, :len(ids[i])] = torch.tensor(ids[i], dtype=torch.long)
        m[r, :len(ids[i])] = 1
    return x.to(device, non_blocking=True), m.to(device, non_blocking=True)


def batch_targets(targets: dict[str, np.ndarray], batch: Sequence[int], device) -> dict[str, Any]:
    import torch
    b = np.asarray(batch)
    return {
        "needs": torch.from_numpy(targets["needs"][b]).to(device),
        "biz": torch.from_numpy(targets["biz"][b]).to(device),
        **{h: torch.from_numpy(targets[h][b]).to(device) for h in ("bt", "gst", "udyam", "city")},
    }


def compute_loss(outputs, tgt: dict[str, Any], weights: dict[str, float]):
    import torch.nn.functional as F
    o = dict(zip(HEADS, (x.float() for x in outputs)))
    parts = {
        "needs": F.binary_cross_entropy_with_logits(o["needs"], tgt["needs"], reduction="none").sum(1).mean(),
        "biz": F.binary_cross_entropy_with_logits(o["biz"].squeeze(-1), tgt["biz"]),
        "gst": F.cross_entropy(o["gst"], tgt["gst"]),
        "udyam": F.cross_entropy(o["udyam"], tgt["udyam"]),
        "city": F.cross_entropy(o["city"], tgt["city"]),
    }
    has_bt = tgt["bt"] != IGNORE
    parts["bt"] = F.cross_entropy(o["bt"][has_bt], tgt["bt"][has_bt]) if bool(has_bt.any()) \
        else o["bt"].sum() * 0.0
    total = sum(weights[h] * parts[h] for h in HEADS)
    return total, {h: float(v.detach()) for h, v in parts.items()}


def set_determinism(seed: int) -> None:
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    import torch
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
    torch.use_deterministic_algorithms(True, warn_only=True)


def amp_dtype():
    import torch
    if not torch.cuda.is_available():
        return None
    return torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16


def predict_logits(model, ids: Sequence[list[int]], pad_id: int, device, batch_size: int = 64,
                   amp: bool = True) -> dict[str, np.ndarray]:
    """Eval-mode logits for every example, in input order (amp=False -> fp32 reference)."""
    import torch
    model.eval()
    lengths = [len(x) for x in ids]
    out = {h: np.zeros((len(ids), w), dtype=np.float32) for h, w in L.ONNX_OUTPUTS.items()}
    dt = amp_dtype() if amp else None
    with torch.inference_mode():
        for batch in bucket_batches(lengths, batch_size, None):
            x, m = collate(ids, batch, pad_id, device)
            with torch.autocast("cuda", dtype=dt, enabled=dt is not None and device.type == "cuda"):
                res = model(x, m)
            for h, r in zip(HEADS, res):
                out[h][batch] = r.float().cpu().numpy()
    return out


def evaluate_loss(model, ids, targets, pad_id, device, weights, batch_size: int = 64) -> dict[str, float]:
    import torch
    model.eval()
    lengths = [len(x) for x in ids]
    tot, parts_sum, n = 0.0, {h: 0.0 for h in HEADS}, 0
    dt = amp_dtype()
    with torch.inference_mode():
        for batch in bucket_batches(lengths, batch_size, None):
            x, m = collate(ids, batch, pad_id, device)
            with torch.autocast("cuda", dtype=dt, enabled=dt is not None and device.type == "cuda"):
                res = model(x, m)
            loss, parts = compute_loss(res, batch_targets(targets, batch, device), weights)
            tot += float(loss) * len(batch)
            for h in HEADS:
                parts_sum[h] += parts[h] * len(batch)
            n += len(batch)
    return {"loss": tot / max(n, 1), **{h: parts_sum[h] / max(n, 1) for h in HEADS}}


def quick_f1(probs: dict[str, np.ndarray], targets: dict[str, np.ndarray]) -> dict[str, float]:
    """Untuned (0.5) validation summary used for the training curve."""
    th = {"needs": {t: 0.5 for t in L.NEED_LABELS}, "biz": 0.5, "bt": 0.5, "gst": 0.5, "udyam": 0.5, "city": 0.5}
    m = head_metrics(probs, targets, th)
    return {"needs_f1": m["needs"]["f1"], "biz_f1": m["biz"]["f1"], "bt_acc": m["bt"].get("argmax_acc", 0.0),
            "gst_exact": m["gst"]["exact"], "udyam_exact": m["udyam"]["exact"], "city_f1": m["city"]["f1"],
            "city_id_acc": city_identity_acc(probs, targets)}


def city_identity_acc(probs: dict[str, np.ndarray], targets: dict[str, np.ndarray]) -> float:
    """Among examples with a gold city: share whose best non-'none' city is the right one (ranking, no threshold)."""
    has = targets["city"] != CITY_NONE
    if not has.any():
        return 0.0
    c = probs["city"][has].copy()
    c[:, CITY_NONE] = -1.0
    return round(float((c.argmax(1) == targets["city"][has]).mean()), 4)


def load_splits(quick: bool) -> dict[str, list[dict[str, Any]]]:
    splits = {s: load_jsonl(DATASET_DIR / f"{s}.jsonl") for s in ("train", "val", "test")}
    if quick:
        rng = random.Random(SEED)
        for s, n in (("train", 2000), ("val", 600), ("test", 600)):
            rng.shuffle(splits[s])
            splits[s] = splits[s][:n]
    return splits


def stage_train(args, hp: dict[str, Any]) -> dict[str, Any]:
    import torch
    set_determinism(hp["seed"])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    splits = load_splits(args.quick)
    tok = load_tokenizer()
    pad_id = tok.pad_token_id
    ids = {s: tokenize(tok, [e["text"] for e in ex]) for s, ex in splits.items() if s != "test"}
    tg = {s: stack_targets(splits[s]) for s in ("train", "val")}
    log(f"train={len(ids['train'])} val={len(ids['val'])} device={device} amp={amp_dtype()} "
        f"mean_len={np.mean([len(x) for x in ids['train']]):.1f} max_len={max(len(x) for x in ids['train'])}")

    keep = ensure_vocab()
    model = build_model(hp["dropout"], keep=keep).to(device)
    if hp.get("standardise", True):
        stats = init_standardisation(model, ids["train"], pad_id, device)
        log(f"pooled-feature standardisation from the initial encoder: {stats}")
    enc_params = [p for n, p in model.named_parameters() if n.startswith("encoder.")]
    no_decay = lambda n: n.endswith("bias") or "LayerNorm" in n or "layer_norm" in n  # noqa: E731
    groups = [
        {"params": [p for n, p in model.named_parameters() if n.startswith("encoder.") and not no_decay(n)],
         "lr": hp["lr_encoder"], "weight_decay": hp["weight_decay"]},
        {"params": [p for n, p in model.named_parameters() if n.startswith("encoder.") and no_decay(n)],
         "lr": hp["lr_encoder"], "weight_decay": 0.0},
        {"params": [p for n, p in model.named_parameters() if not n.startswith("encoder.")],
         "lr": hp["lr_heads"], "weight_decay": 0.0},
    ]
    assert sum(len(g["params"]) for g in groups[:2]) == len(enc_params)
    opt = torch.optim.AdamW(groups, betas=(0.9, 0.999), eps=1e-8)
    epochs = 1 if args.quick else hp["epochs"]
    lengths = [len(x) for x in ids["train"]]
    steps_per_epoch = math.ceil(len(lengths) / hp["batch_size"])
    total = steps_per_epoch * epochs
    warm = max(1, int(hp["warmup_ratio"] * total))
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: (s + 1) / warm if s < warm else max(0.0, (total - s) / max(1, total - warm)))
    dt = amp_dtype()
    scaler = torch.amp.GradScaler("cuda", enabled=dt == torch.float16)
    curve, best = [], None
    step, t0 = 0, time.time()
    for ep in range(epochs):
        model.train()
        rng = random.Random(hp["seed"] * 1000 + ep)
        run, run_n = 0.0, 0
        for batch in bucket_batches(lengths, hp["batch_size"], rng, hp["bucket_mult"]):
            x, m = collate(ids["train"], batch, pad_id, device)
            with torch.autocast("cuda", dtype=dt, enabled=dt is not None and device.type == "cuda"):
                res = model(x, m)
            loss, _ = compute_loss(res, batch_targets(tg["train"], batch, device), hp["loss_weights"])
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), hp["max_grad_norm"])
            scaler.step(opt)
            scaler.update()
            sched.step()
            step += 1
            run += float(loss) * len(batch)
            run_n += len(batch)
            if step % 200 == 0:
                log(f"ep {ep + 1} step {step}/{total} train_loss {run / run_n:.4f} "
                    f"{(time.time() - t0) / step:.3f}s/step")
        val = evaluate_loss(model, ids["val"], tg["val"], pad_id, device, hp["loss_weights"])
        vprobs = logits_to_probs(predict_logits(model, ids["val"], pad_id, device))
        q = quick_f1(vprobs, tg["val"])
        row = {"epoch": ep + 1, "train_loss": round(run / max(run_n, 1), 4),
               "val_loss": round(val["loss"], 4), "val_parts": {h: round(v, 4) for h, v in val.items() if h != "loss"},
               "val_at_0.5": q, "elapsed_s": round(time.time() - t0, 1)}
        curve.append(row)
        log(f"epoch {ep + 1}: {json.dumps(row)}")
        if best is None or val["loss"] < best["val_loss"]:
            best = {"epoch": ep + 1, "val_loss": val["loss"]}
            BUILD_DIR.mkdir(parents=True, exist_ok=True)
            torch.save({"state_dict": model.state_dict(), "epoch": ep + 1, "hparams": hp, "keep": keep,
                        "quick": bool(args.quick)}, BUILD_DIR / "best.pt")
            log(f"  saved best.pt (epoch {ep + 1})")
        write_json(BUILD_DIR / "train_log.json", {"curve": curve, "best": best})
    info = {
        "curve": curve, "best_epoch": best["epoch"], "best_val_loss": round(best["val_loss"], 4),
        "train_time_s": round(time.time() - t0, 1), "steps": step, "epochs_run": epochs,
        "device": torch.cuda.get_device_name(0) if device.type == "cuda" else "cpu",
        "amp": str(dt).replace("torch.", "") if dt is not None else "fp32",
        "n_train": len(ids["train"]), "n_val": len(ids["val"]), "quick": bool(args.quick),
    }
    write_json(BUILD_DIR / "train_log.json", info)
    del model, opt
    torch.cuda.empty_cache()
    return info


def load_trained(device, attn: str = "sdpa"):
    import torch
    ck = torch.load(BUILD_DIR / "best.pt", map_location="cpu", weights_only=False)
    model = build_model(ck["hparams"]["dropout"], attn=attn, keep=ck.get("keep"))
    model.load_state_dict(ck["state_dict"])
    return model.to(device).eval(), ck


# ---------------------------------------------------------------------------
# Calibration + metrics
# ---------------------------------------------------------------------------
def save_npz(path: Path, arrays: dict[str, np.ndarray]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **arrays)


def load_npz(path: Path) -> dict[str, np.ndarray]:
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def by_lang_summary(examples, probs, targets, thresholds) -> dict[str, Any]:
    langs = np.array([e["lang"] for e in examples])
    out = {}
    for lang in sorted(set(langs)):
        p, t = subset(probs, targets, langs == lang)
        m = head_metrics(p, t, thresholds)
        out[lang] = {"n": int((langs == lang).sum()), "needs_f1": m["needs"]["f1"],
                     "needs_fp_on_empty": m["needs"]["fp_rate_on_empty"], "biz_f1": m["biz"]["f1"],
                     "bt_decoded_acc": m["bt"].get("decoded_acc"), "gst_f1": m["gst"]["f1"],
                     "udyam_f1": m["udyam"]["f1"], "city_f1": m["city"]["f1"]}
    return out


def report_block(examples, probs, targets, thresholds, oov: np.ndarray | None = None) -> dict[str, Any]:
    block = {"n": len(examples), "heads": head_metrics(probs, targets, thresholds)}
    if oov is not None and oov.any():
        p, t = subset(probs, targets, oov)
        m = head_metrics(p, t, thresholds)
        block["lexical_oov_business"] = {"n": int(oov.sum()), "biz": m["biz"], "bt": m["bt"]}
    block["by_lang"] = by_lang_summary(examples, probs, targets, thresholds)
    return block


def stage_calibrate(args) -> dict[str, Any]:
    import torch
    set_determinism(SEED)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    splits = load_splits(args.quick)
    tok = load_tokenizer()
    model, ck = load_trained(device)
    logits = {}
    for s in ("val", "test"):
        ids = tokenize(tok, [e["text"] for e in splits[s]])
        logits[s] = predict_logits(model, ids, tok.pad_token_id, device, amp=False)
        save_npz(BUILD_DIR / f"{s}_logits_torch.npz", logits[s])
    del model
    torch.cuda.empty_cache()
    probs = {s: logits_to_probs(v) for s, v in logits.items()}
    tg = {s: stack_targets(splits[s]) for s in ("val", "test")}
    thresholds = calibrate(probs["val"], tg["val"])
    oov = oov_mask(splits["test"], held_out_phrases())
    res = {
        "thresholds": thresholds,
        "val": report_block(splits["val"], probs["val"], tg["val"], thresholds),
        "test": report_block(splits["test"], probs["test"], tg["test"], thresholds, oov),
        "checkpoint_epoch": ck["epoch"], "quick": bool(args.quick),
    }
    res["trust_needs_torch"] = trust_needs_from(res["test"]["heads"])
    write_json(BUILD_DIR / "calibration.json", res)
    t = res["test"]["heads"]
    log(f"thresholds: {json.dumps({k: v for k, v in thresholds.items() if k != 'needs'})} "
        f"needs={sorted(set(round(x, 3) for x in thresholds['needs'].values()))}")
    log(f"test (torch fp32): needs P/R/F1 {t['needs']['precision']}/{t['needs']['recall']}/{t['needs']['f1']} "
        f"fp_on_empty {t['needs']['fp_rate_on_empty']} | biz F1 {t['biz']['f1']} | bt {t['bt']} | "
        f"gst F1 {t['gst']['f1']} udyam F1 {t['udyam']['f1']} city F1 {t['city']['f1']} | "
        f"trust_needs {res['trust_needs_torch']}")
    return res


# ---------------------------------------------------------------------------
# Export + quantisation
# ---------------------------------------------------------------------------
def ort_session(path: Path, threads: int = 0):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if threads:
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])


def ort_logits(sess, ids: Sequence[list[int]], pad_id: int, batch_size: int = 32) -> dict[str, np.ndarray]:
    lengths = [len(x) for x in ids]
    out = {h: np.zeros((len(ids), w), dtype=np.float32) for h, w in L.ONNX_OUTPUTS.items()}
    for batch in bucket_batches(lengths, batch_size, None):
        width = max(lengths[i] for i in batch)
        x = np.full((len(batch), width), pad_id, dtype=np.int64)
        m = np.zeros((len(batch), width), dtype=np.int64)
        for r, i in enumerate(batch):
            x[r, :lengths[i]] = ids[i]
            m[r, :lengths[i]] = 1
        res = sess.run(list(HEADS), {"input_ids": x, "attention_mask": m})
        for h, r in zip(HEADS, res):
            out[h][batch] = r
    return out


def export_fp32(model, path: Path, pad_id: int) -> dict[str, Any]:
    """torch.onnx.export, legacy (TorchScript) exporter first, dynamo exporter as fallback."""
    import torch
    x = torch.tensor([[0, 1000, 2000, 3000, 2], [0, 1500, 2, pad_id, pad_id]], dtype=torch.long)
    m = (x != pad_id).long()
    tried = []
    for dynamo in (False, True):
        try:
            if path.exists():
                path.unlink()
            kw: dict[str, Any] = dict(input_names=list(L.ONNX_INPUTS), output_names=list(HEADS),
                                      opset_version=OPSET, dynamo=dynamo)
            if dynamo:
                b, s = torch.export.Dim("batch"), torch.export.Dim("seq", max=512)
                kw.update(dynamic_shapes={"input_ids": {0: b, 1: s}, "attention_mask": {0: b, 1: s}},
                          external_data=False)
            else:
                kw.update(dynamic_axes={n: {0: "batch", 1: "seq"} for n in L.ONNX_INPUTS} |
                          {h: {0: "batch"} for h in HEADS}, do_constant_folding=True)
            with torch.no_grad():
                torch.onnx.export(model, (x, m), str(path), **kw)
            import onnx
            onnx.checker.check_model(str(path))
            proto = onnx.load(str(path), load_external_data=False)
            return {"exporter": "dynamo" if dynamo else "torchscript", "opset": OPSET,
                    "opset_imports": {o.domain or "ai.onnx": o.version for o in proto.opset_import},
                    "outputs": [o.name for o in proto.graph.output], "tried": tried}
        except Exception as exc:  # pragma: no cover - depends on the torch build
            tried.append(f"dynamo={dynamo}: {type(exc).__name__}: {str(exc)[:300]}")
            log(f"export with dynamo={dynamo} failed: {tried[-1]}")
    raise RuntimeError("ONNX export failed: " + " | ".join(tried))


def quantize(fp32: Path, out: Path, per_channel: bool) -> None:
    from onnxruntime.quantization import QuantType, quantize_dynamic
    quantize_dynamic(str(fp32), str(out), per_channel=per_channel, reduce_range=False,
                     weight_type=QuantType.QInt8)


_APP_LOAD_CHECK = r"""
import json, sys
import numpy as np, onnxruntime as ort
s = ort.InferenceSession(sys.argv[1], providers=["CPUExecutionProvider"])
x = np.array([[0, 1000, 2000, 2], [0, 1500, 2, 1]], dtype=np.int64)
m = (x != 1).astype(np.int64)
outs = s.run(None, {"input_ids": x, "attention_mask": m})
print(json.dumps({"onnxruntime": ort.__version__, "inputs": [i.name for i in s.get_inputs()],
                  "outputs": {o.name: list(r.shape) for o, r in zip(s.get_outputs(), outs)}}))
"""


def stage_export(args) -> dict[str, Any]:
    import torch
    from tokenizers import Tokenizer
    set_determinism(SEED)
    cal = json.loads((BUILD_DIR / "calibration.json").read_text())
    thresholds = cal["thresholds"]
    splits = load_splits(args.quick)
    tok = load_tokenizer()
    pad_id = tok.pad_token_id
    model, _ = load_trained(torch.device("cpu"), attn="eager")
    fold_standardisation(model)
    fp32 = BUILD_DIR / "model_fp32.onnx"
    t0 = time.time()
    exp = export_fp32(model, fp32, pad_id)
    log(f"exported fp32 ONNX via {exp['exporter']} in {time.time() - t0:.1f}s ({fp32.stat().st_size / 1e6:.1f} MB)")

    # tokenizer.json: the restricted tokenizer; same segmentation as the base tokenizer on val + test?
    ONNX_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BUILD_DIR / "tokenizer.json", ONNX_DIR / "tokenizer.json")
    base_tok = Tokenizer.from_file(str(Path(model_path()) / "tokenizer.json"))
    base_tok.no_padding()
    base_tok.enable_truncation(max_length=L.MAX_LENGTH)
    remap = {old: new for new, old in enumerate(json.loads((BUILD_DIR / "vocab_keep.json").read_text()))}
    val_texts = [e["text"] for e in splits["val"]]
    hf_ids = tokenize(Tok(ONNX_DIR / "tokenizer.json"), val_texts)
    chk_texts = val_texts + [e["text"] for e in splits["test"]]
    base_ids = [[remap.get(i, -1) for i in e.ids] for e in base_tok.encode_batch([L.TEXT_PREFIX + t for t in chk_texts])]
    tok_agree = float(np.mean([a == b for a, b in zip(base_ids, hf_ids + tokenize(tok, chk_texts[len(val_texts):]))]))
    log(f"restricted tokenizer vs base tokenizer: {tok_agree:.4f} identical id sequences on val+test")

    # fp32 ONNX vs torch on 200 val texts
    n_chk = min(200, len(hf_ids))
    ref = predict_logits(model, hf_ids[:n_chk], pad_id, torch.device("cpu"), amp=False)
    del model
    sess = ort_session(fp32)
    got = ort_logits(sess, hf_ids[:n_chk], pad_id)
    del sess
    max_diff = {h: float(np.abs(ref[h] - got[h]).max()) for h in HEADS}
    log(f"fp32 ONNX vs torch max |diff| on {n_chk} val texts: {max_diff}")

    # INT8 dynamic quantisation; decision agreement vs torch on all val texts
    torch_val = logits_to_probs(load_npz(BUILD_DIR / "val_logits_torch.npz"))
    attempts = []
    best = None
    for per_channel in (False, True):
        out = BUILD_DIR / f"model_int8{'_pc' if per_channel else ''}.onnx"
        quantize(fp32, out, per_channel)
        sess = ort_session(out, threads=2)
        # batch size 1 = the runtime call pattern (dynamic INT8 quantises activations per tensor, so a padded
        # batch would see slightly different scales than the provider does)
        lg = ort_logits(sess, hf_ids, pad_id, batch_size=1)
        del sess
        agree = decision_agreement(torch_val, logits_to_probs(lg), thresholds)
        att = {"per_channel": per_channel, "bytes": out.stat().st_size, "agreement": agree,
               "min_agreement": min(agree.values())}
        attempts.append(att)
        log(f"INT8 per_channel={per_channel}: {out.stat().st_size / 1e6:.1f} MB agreement {agree}")
        if best is None or att["min_agreement"] > best[0]["min_agreement"]:
            best = (att, out, lg)
        if att["min_agreement"] >= 0.98 and not per_channel:
            break
    att, chosen, int8_val_logits = best
    shutil.copyfile(chosen, ONNX_DIR / "model.onnx")
    save_npz(BUILD_DIR / "val_logits_int8.npz", int8_val_logits)

    # INT8 test metrics (the deployed model) with the validation thresholds
    sess = ort_session(ONNX_DIR / "model.onnx", threads=2)
    test_ids = tokenize(tok, [e["text"] for e in splits["test"]])
    int8_test_logits = ort_logits(sess, test_ids, pad_id, batch_size=1)
    del sess
    save_npz(BUILD_DIR / "test_logits_int8.npz", int8_test_logits)
    tg = {s: stack_targets(splits[s]) for s in ("val", "test")}
    oov = oov_mask(splits["test"], held_out_phrases())
    int8 = {
        "val": report_block(splits["val"], logits_to_probs(int8_val_logits), tg["val"], thresholds),
        "test": report_block(splits["test"], logits_to_probs(int8_test_logits), tg["test"], thresholds, oov),
    }
    test_agree = decision_agreement(logits_to_probs(load_npz(BUILD_DIR / "test_logits_torch.npz")),
                                    logits_to_probs(int8_test_logits), thresholds)

    # Does it load and run in the app venv's onnxruntime?
    app_check: dict[str, Any] = {"python": _rel(APP_PYTHON)}
    try:
        r = subprocess.run([str(APP_PYTHON), "-c", _APP_LOAD_CHECK, str(ONNX_DIR / "model.onnx")],
                           capture_output=True, text=True, timeout=300, cwd=str(BUILD_DIR))
        app_check.update(json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0
                         else {"error": r.stderr[-800:]})
    except Exception as exc:
        app_check["error"] = f"{type(exc).__name__}: {exc}"
    log(f"app venv load check: {app_check}")

    checks = {
        "export": exp, "fp32_bytes": fp32.stat().st_size,
        "fp32_vs_torch_max_abs_diff": max_diff, "fp32_vs_torch_n": n_chk,
        "restricted_tokenizer_identical_ids_val_test": round(tok_agree, 4),
        "int8_eval_batch_size": 1,
        "int8_attempts": attempts, "int8_chosen": {"per_channel": att["per_channel"], "bytes": att["bytes"]},
        "int8_vs_torch_agreement_val": att["agreement"], "int8_vs_torch_agreement_test": test_agree,
        "agreement_gate": 0.98, "agreement_pass": att["min_agreement"] >= 0.98,
        "int8_metrics": int8, "trust_needs_int8": trust_needs_from(int8["test"]["heads"]),
        "app_venv_load": app_check,
    }
    write_json(BUILD_DIR / "export_checks.json", checks)
    if not checks["agreement_pass"] and not getattr(args, "allow_low_agreement", False):
        # The INT8 model would decide differently from the calibrated model on > 2% of examples: do not ship it.
        (ONNX_DIR / "model.onnx").unlink(missing_ok=True)
        raise RuntimeError(f"INT8 decision agreement {att['min_agreement']:.4f} < 0.98; model.onnx removed "
                           "(re-run with --allow-low-agreement to keep it anyway)")
    t = int8["test"]["heads"]
    log(f"INT8 test: needs P/R/F1 {t['needs']['precision']}/{t['needs']['recall']}/{t['needs']['f1']} "
        f"fp_on_empty {t['needs']['fp_rate_on_empty']} | biz F1 {t['biz']['f1']} | bt decoded "
        f"{t['bt'].get('decoded_acc')} | gst {t['gst']['f1']} udyam {t['udyam']['f1']} city {t['city']['f1']} | "
        f"trust_needs {checks['trust_needs_int8']}")
    return checks


# ---------------------------------------------------------------------------
# CPU benchmark in a fresh process (app venv: onnxruntime + tokenizers only)
# ---------------------------------------------------------------------------
_BENCH_CODE = r"""
import json, sys, time
def rss():
    out = {}
    with open("/proc/self/status") as fh:
        for line in fh:
            if line.startswith(("VmRSS:", "VmHWM:")):
                out[line.split(":")[0]] = int(line.split()[1]) / 1024.0
    return out
model_dir, texts_file, threads, prefix, max_len = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], int(sys.argv[5])
r0 = rss()
import numpy as np, onnxruntime as ort
from tokenizers import Tokenizer
r_import = rss()
so = ort.SessionOptions()
so.intra_op_num_threads = threads
so.inter_op_num_threads = 1
so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
t = time.perf_counter()
sess = ort.InferenceSession(model_dir + "/model.onnx", so, providers=["CPUExecutionProvider"])
tok = Tokenizer.from_file(model_dir + "/tokenizer.json")
tok.no_padding()
tok.enable_truncation(max_length=max_len)
load_ms = (time.perf_counter() - t) * 1000
r_load = rss()
texts = json.load(open(texts_file, encoding="utf-8"))
def run(text):
    ids = tok.encode(prefix + text).ids
    x = np.array([ids], dtype=np.int64)
    return sess.run(None, {"input_ids": x, "attention_mask": np.ones_like(x)})
for w in texts[:5]:
    run(w)
r_warm = rss()
lat = []
for text in texts:
    t = time.perf_counter()
    run(text)
    lat.append((time.perf_counter() - t) * 1000)
lat = np.array(lat)
print(json.dumps({"onnxruntime": ort.__version__, "cpu_threads": threads, "n": len(lat),
                  "p50_ms": round(float(np.percentile(lat, 50)), 2), "p95_ms": round(float(np.percentile(lat, 95)), 2),
                  "mean_ms": round(float(lat.mean()), 2), "max_ms": round(float(lat.max()), 2),
                  "load_ms": round(load_ms, 1), "rss_mb": {"start": r0, "after_imports": r_import,
                  "after_load": r_load, "after_warmup": r_warm, "after_bench": rss()}}))
"""


def stage_bench(args) -> dict[str, Any]:
    splits = load_splits(args.quick)
    texts = [e["text"] for e in splits["test"]][:300]
    tf = BUILD_DIR / "bench_texts.json"
    write_json(tf, texts)
    py = args.bench_python or str(APP_PYTHON)
    cmd = [py, "-c", _BENCH_CODE, str(ONNX_DIR), str(tf), "1", L.TEXT_PREFIX, str(L.MAX_LENGTH)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=str(BUILD_DIR))
    if r.returncode != 0 and "No module named 'tokenizers'" in r.stderr and not args.bench_python:
        log("app venv has no tokenizers yet; benchmarking in an ephemeral uv env with the app's onnxruntime")
        ort_v = subprocess.run([str(APP_PYTHON), "-c", "import onnxruntime as o; print(o.__version__)"],
                               capture_output=True, text=True).stdout.strip() or "1.31.1"
        cmd = ["uv", "run", "--no-project", "--with", f"onnxruntime=={ort_v}", "--with", "tokenizers",
               "--with", "numpy", "python", "-I", "-c", _BENCH_CODE] + cmd[3:]
        py = f"uv ephemeral (onnxruntime=={ort_v} + tokenizers)"
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=str(BUILD_DIR))
    if r.returncode != 0:
        raise RuntimeError(f"benchmark failed: {r.stderr[-1500:]}")
    res = json.loads(r.stdout.strip().splitlines()[-1])
    res["python"] = _rel(py) if os.path.sep in str(py) and not str(py).startswith("uv ") else py
    res["host"] = platform.processor() or platform.machine()
    try:
        res["cpu_model"] = next(line.split(":", 1)[1].strip() for line in open("/proc/cpuinfo")
                                if line.startswith("model name"))
    except (OSError, StopIteration):
        pass
    write_json(BUILD_DIR / "bench.json", res)
    log(f"bench: p50 {res['p50_ms']} ms p95 {res['p95_ms']} ms over {res['n']} texts; "
        f"RSS after load {res['rss_mb']['after_load']['VmRSS']:.1f} MB, after bench {res['rss_mb']['after_bench']}")
    return res


# ---------------------------------------------------------------------------
# Card
# ---------------------------------------------------------------------------
def stage_card(args, hp: dict[str, Any]) -> dict[str, Any]:
    manifest = json.loads((DATASET_DIR / "manifest.json").read_text(encoding="utf-8"))
    cal = json.loads((BUILD_DIR / "calibration.json").read_text())
    chk = json.loads((BUILD_DIR / "export_checks.json").read_text())
    train = json.loads((BUILD_DIR / "train_log.json").read_text())
    bench = json.loads((BUILD_DIR / "bench.json").read_text()) if (BUILD_DIR / "bench.json").exists() else None
    files = {}
    for name in ("model.onnx", "tokenizer.json"):
        p = ONNX_DIR / name
        files[name] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
    int8 = chk["int8_metrics"]
    metrics = {
        "model": "int8 onnx (deployed); thresholds from the validation split",
        "val": int8["val"], "test": int8["test"],
        "torch_fp32": {"val": cal["val"], "test": cal["test"]},
    }
    training = {
        "hyperparameters": hp, "seed": hp["seed"], "epochs": train.get("epochs_run"),
        "best_epoch": train.get("best_epoch"), "best_val_loss": train.get("best_val_loss"),
        "selection": "lowest validation loss", "steps": train.get("steps"),
        "train_time_s": train.get("train_time_s"), "device": train.get("device"), "amp": train.get("amp"),
        "curve": train.get("curve"), "n_train": train.get("n_train"), "n_val": train.get("n_val"),
        "quick": train.get("quick"),
        "library_versions": lib_versions(["torch", "transformers", "tokenizers", "onnx", "onnxscript",
                                          "onnxruntime", "safetensors", "numpy"]),
        "deterministic": "cudnn.deterministic, use_deterministic_algorithms(warn_only), CUBLAS_WORKSPACE_CONFIG",
    }
    quant = {"method": "onnxruntime.quantization.quantize_dynamic", "weight_type": "QInt8",
             "per_channel": chk["int8_chosen"]["per_channel"], "reduce_range": False,
             "attempts": [{k: a[k] for k in ("per_channel", "bytes", "min_agreement")} for a in chk["int8_attempts"]],
             "decision_agreement_vs_torch": {"val": chk["int8_vs_torch_agreement_val"],
                                             "test": chk["int8_vs_torch_agreement_test"]},
             "exporter": chk["export"]["exporter"], "opset": chk["export"]["opset"],
             "fp32_vs_torch_max_abs_diff": chk["fp32_vs_torch_max_abs_diff"]}
    latency = None
    rss = None
    if bench:
        latency = {k: bench[k] for k in ("cpu_threads", "p50_ms", "p95_ms", "mean_ms", "max_ms", "n", "load_ms")}
        latency.update({"onnxruntime": bench.get("onnxruntime"), "cpu_model": bench.get("cpu_model"),
                        "includes": "tokenisation + one batch-1 inference", "runner": bench.get("python")})
        rss = round(bench["rss_mb"]["after_load"]["VmRSS"], 1)
        latency["rss_detail_mb"] = bench["rss_mb"]
    card = build_card(thresholds=cal["thresholds"], metrics=metrics, trust_needs=chk["trust_needs_int8"],
                      manifest=manifest, training=training, quantization=quant, files=files, latency=latency,
                      rss_mb=rss, export_checks={k: chk[k] for k in (
                          "fp32_vs_torch_n", "restricted_tokenizer_identical_ids_val_test", "agreement_gate",
                          "agreement_pass", "app_venv_load")})
    keep = json.loads((BUILD_DIR / "vocab_keep.json").read_text())
    card["vocabulary"] = {
        "restricted": True, "kept_pieces": len(keep), "base_pieces": 250002,
        "unicode_blocks": [name for _, _, name in KEEP_RANGES],
        "why": "the full 250k-piece Unigram tokenizer alone costs ~290 MB RSS; the restricted one keeps every piece "
               "made of Latin, Indic-script, punctuation, symbol and emoji characters, so in-script text tokenises "
               "identically (word embeddings sliced to the kept ids)",
        "identical_ids_val_test": chk["restricted_tokenizer_identical_ids_val_test"],
    }
    card["artifact_mb"] = round(sum(f["bytes"] for f in files.values()) / 1e6, 1)
    write_json(ONNX_DIR / "nlu_model_card.json", card)
    write_json(DOCS_CARD, card)
    log(f"card written: {ONNX_DIR / 'nlu_model_card.json'} (+ {DOCS_CARD}) trust_needs={card['trust_needs']}")
    return card


def main(argv: list[str] | None = None) -> int:
    global BUILD_DIR, ONNX_DIR
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--quick", action="store_true", help="smoke run: 1 epoch on a small subset, outputs under "
                    "var/ml/nlu_build/quick/ (never the deployed nlu_onnx/)")
    ap.add_argument("--stages", default="train,calibrate,export,bench,card")
    ap.add_argument("--epochs", type=int, default=DEFAULT_HPARAMS["epochs"])
    ap.add_argument("--lr-encoder", type=float, default=DEFAULT_HPARAMS["lr_encoder"])
    ap.add_argument("--lr-heads", type=float, default=DEFAULT_HPARAMS["lr_heads"])
    ap.add_argument("--no-standardise", action="store_true", help="ablation: no pooled-feature standardisation")
    ap.add_argument("--allow-low-agreement", action="store_true",
                    help="ship the INT8 model even when its decisions agree with torch on < 98% of val texts")
    ap.add_argument("--bench-python", default=None, help="interpreter for the CPU benchmark (default backend/.venv)")
    args = ap.parse_args(argv)
    hp = json.loads(json.dumps(DEFAULT_HPARAMS))
    hp.update(epochs=args.epochs, lr_encoder=args.lr_encoder, lr_heads=args.lr_heads,
              standardise=not args.no_standardise)
    if args.quick:
        BUILD_DIR = BUILD_DIR / "quick"
        ONNX_DIR = BUILD_DIR / "nlu_onnx"
    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    log(f"stages={stages} quick={args.quick} build={BUILD_DIR} onnx={ONNX_DIR}")
    t0 = time.time()
    if "train" in stages:
        stage_train(args, hp)
    if "calibrate" in stages:
        stage_calibrate(args)
    if "export" in stages:
        stage_export(args)
    if "bench" in stages:
        stage_bench(args)
    if "card" in stages and not args.quick:
        stage_card(args, hp)
    elif "card" in stages:
        log("quick mode: card stage skipped (a smoke model must never look deployable)")
    log(f"done in {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
