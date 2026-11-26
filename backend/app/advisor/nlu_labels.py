"""Label space of the on-host NLU model (``local_nlu``). OWNERSHIP: advisor agent.

One source of truth shared by the dataset builder (scripts/build_nlu_dataset.py), the trainer
(scripts/train_advisor_nlu.py), the runtime provider (advisor/llm/local_nlu.py) and the evaluation
harness (scripts/eval_advisor_nlu.py). Everything here is derived from the deterministic taxonomy in
``catalogue.segments`` and ``advisor.nlu``, so the model can only ever name things the rules engine knows.

The model only fills the gaps listed in ``nlu.LLM_EXTRACT_SCHEMA`` that need language understanding:
business type (+ "is this a business at all?"), city, GSTIN / Udyam status and needs. Numbers stay with
the deterministic extractor, which always wins in ``nlu.merge``.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.advisor.nlu import BUSINESS_EXTRA, NEED_TAGS
from app.catalogue.segments import CITIES, DATASET_TYPES, EXTRA_CITIES

LABEL_SPEC_VERSION = 1

SEGMENTS: tuple[str, ...] = ("micro", "prof", "multi", "mfg")

# Canonical business types the NLU may output: the 35 dataset types plus the canonical extras that
# advisor.nlu.BUSINESS_EXTRA already maps to (they are "specific" businesses for nlu.is_specific_business).
EXTRA_CANONICAL: tuple[str, ...] = tuple(sorted(set(BUSINESS_EXTRA.values()) - set(DATASET_TYPES)))
BT_CANONICAL: tuple[str, ...] = tuple(sorted(DATASET_TYPES)) + EXTRA_CANONICAL
# A real business that is not one of the canonical types ("car garage", "tent house", "brick kiln").
BT_OTHER: tuple[str, ...] = tuple(f"other:{s}" for s in SEGMENTS)
BT_LABELS: tuple[str, ...] = BT_CANONICAL + BT_OTHER

_EXTRA_SEGMENT = {"Restaurant": "micro", "Gym": "micro", "IT services office": "prof"}
SEGMENT_OF: dict[str, str] = {**DATASET_TYPES, **{k: _EXTRA_SEGMENT[k] for k in EXTRA_CANONICAL},
                              **{f"other:{s}": s for s in SEGMENTS}}

# A micro/prof/micro-extra type said together with 2+ sites or a chain word becomes its chain type
# (same rule as catalogue.segments.CHAIN_OF + advisor.nlu._CHAIN_EXTRA). Types without an entry stay as they are.
CHAIN_OF: dict[str, str] = {
    "Pharmacy": "Pharmacy chain", "Bakery": "Bakery chain", "Boutique": "Apparel retail chain",
    "Mobile repair shop": "Electronics retail chain", "Restaurant": "Restaurant chain", "Gym": "Gym chain",
}

# What the provider returns for "a business of type other:<segment>" when it cannot reuse the owner's own
# words. Each label is classified into its segment by catalogue.segments.classify_detail (checked in tests),
# and none is "specific" (nlu.is_specific_business), so a later, specific answer can still replace it.
GENERIC_BUSINESS: dict[str, str] = {
    "micro": "Local shop or service",
    "prof": "Professional office",
    "multi": "Multi-outlet business chain",
    "mfg": "Small manufacturing unit",
}

CITY_KNOWN: tuple[str, ...] = tuple(sorted({**CITIES, **EXTRA_CITIES}))
CITY_LABELS: tuple[str, ...] = CITY_KNOWN + ("none",)

# GSTIN / Udyam heads: three classes. "unknown" = the message does not say (the model must abstain).
REG_LABELS: tuple[str, ...] = ("unknown", "true", "false")
REG_VALUE: dict[str, bool | None] = {"unknown": None, "true": True, "false": False}

NEED_LABELS: tuple[str, ...] = tuple(NEED_TAGS)

# ONNX contract: inputs int64 [batch, seq]; outputs float32 logits, one per head, in this order.
ONNX_INPUTS: tuple[str, ...] = ("input_ids", "attention_mask")
ONNX_OUTPUTS: dict[str, int] = {
    "needs": len(NEED_LABELS),   # independent sigmoids
    "biz": 1,                    # sigmoid: "the message states the owner's business type"
    "bt": len(BT_LABELS),        # softmax, meaningful only when biz fires
    "gst": len(REG_LABELS),      # softmax
    "udyam": len(REG_LABELS),    # softmax
    "city": len(CITY_LABELS),    # softmax ("none" = no city stated)
}

# Text fed to the encoder: e5 models are trained with a "query: " prefix.
TEXT_PREFIX = "query: "
MAX_LENGTH = 128


def segment_of(label: str | None) -> str | None:
    return SEGMENT_OF.get(label) if label else None


def label_spec() -> dict[str, Any]:
    """Serialisable label lists (written into nlu_model_card.json by the trainer)."""
    return {
        "version": LABEL_SPEC_VERSION,
        "needs": list(NEED_LABELS),
        "bt": list(BT_LABELS),
        "gst": list(REG_LABELS),
        "udyam": list(REG_LABELS),
        "city": list(CITY_LABELS),
        "segment_of": dict(SEGMENT_OF),
        "text_prefix": TEXT_PREFIX,
        "max_length": MAX_LENGTH,
    }


def label_spec_hash(spec: dict[str, Any] | None = None) -> str:
    """Stable short hash of a label spec: a model card whose hash differs was trained on other labels."""
    raw = json.dumps(spec or label_spec(), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]
