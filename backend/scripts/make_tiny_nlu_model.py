"""Build the tiny hand-wired NLU test model in tests/fixtures/nlu_tiny/ (a few KB, committed).

It has the exact ONNX I/O contract of the real model (nlu_labels.ONNX_INPUTS / ONNX_OUTPUTS, SPEC 3) but no
training: a WordLevel tokenizer, an embedding table whose rows are one-hot "features", attention-masked SUM pooling
and one MatMul+Add per head with hand-set weights, so chosen words fire chosen outputs:

    cctv / camera            -> needs[cctv]          wifi -> needs[wifi_guest]      upi -> needs[upi_pos]
    garage / tent / puncture -> biz + bt[other:micro]   (an OOV business: the provider keeps the owner's phrase)
    chemist / pharmacy       -> biz + bt[Pharmacy]
    kiln / bricks            -> biz + bt[other:mfg]     detective -> biz + bt[other:prof]
    gst + yes / gst + no     -> gst true / false     (gst alone or yes alone -> unknown)
    udyam + yes / udyam + no -> udyam true / false
    registered               -> gst true WITHOUT the word "gst" (tests that nlu.merge still drops it)
    lucknow / indore         -> city
    anything else            -> every head below threshold (abstain)

Run (from backend/):
    uv run --no-project --with onnx --with numpy --with tokenizers python scripts/make_tiny_nlu_model.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
from tokenizers import Tokenizer, models, normalizers, pre_tokenizers, processors

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.advisor import nlu_labels as L  # stdlib-only module chain, importable without the app venv

OUT = BACKEND / "tests" / "fixtures" / "nlu_tiny"
SPECIALS = ["<s>", "<pad>", "</s>", "<unk>"]  # ids 0..3, like XLM-R

# feature name -> words that switch it on
FEATURES: dict[str, list[str]] = {
    "cctv": ["cctv", "camera", "cameras"],
    "wifi": ["wifi"],
    "upi": ["upi"],
    "oov_micro": ["garage", "tent", "puncture"],
    "chemist": ["chemist", "pharmacy"],
    "oov_mfg": ["kiln", "bricks"],
    "oov_prof": ["detective"],
    "gst": ["gst"],
    "yes": ["yes", "haan"],
    "no": ["no", "nahi", "nahin"],
    "udyam": ["udyam", "msme"],
    "registered": ["registered"],
    "lucknow": ["lucknow"],
    "indore": ["indore"],
}
FILLER = [
    "hello", "hi", "hey", "how", "are", "you", "i", "we", "my", "our", "a", "an", "the", "is", "am", "have", "has",
    "run", "own", "shop", "store", "house", "agency", "unit", "in", "at", "of", "and", "for", "need", "want",
    "please", "mera", "meri", "hamara", "hai", "hain", "hu", "hoon", "mein", "chahiye", "ka", "ki", "ke", "bhi",
    "aur", "good", "morning", "thanks", "ok", "what", "can", "do", "it", "this", "that", "business",
]


def build_tokenizer() -> tuple[Tokenizer, dict[str, int]]:
    words = [w for ws in FEATURES.values() for w in ws] + FILLER
    vocab = {t: i for i, t in enumerate(SPECIALS)}
    for w in words:
        vocab.setdefault(w, len(vocab))
    tok = Tokenizer(models.WordLevel(vocab=vocab, unk_token="<unk>"))
    tok.normalizer = normalizers.Sequence([normalizers.NFC(), normalizers.Lowercase()])
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.post_processor = processors.TemplateProcessing(
        single="<s> $A </s>", pair="<s> $A </s> </s> $B </s>", special_tokens=[("<s>", 0), ("</s>", 2)])
    return tok, vocab


def build_weights(vocab: dict[str, int]) -> dict[str, np.ndarray]:
    feats = list(FEATURES)
    f = {name: i for i, name in enumerate(feats)}
    d = len(feats)
    emb = np.zeros((len(vocab), d), dtype=np.float32)
    for name, words in FEATURES.items():
        for w in words:
            emb[vocab[w], f[name]] = 1.0

    w = {h: np.zeros((d, n), dtype=np.float32) for h, n in L.ONNX_OUTPUTS.items()}
    b = {h: np.zeros((n,), dtype=np.float32) for h, n in L.ONNX_OUTPUTS.items()}
    need = {t: i for i, t in enumerate(L.NEED_LABELS)}
    bt = {t: i for i, t in enumerate(L.BT_LABELS)}
    reg = {t: i for i, t in enumerate(L.REG_LABELS)}
    city = {t: i for i, t in enumerate(L.CITY_LABELS)}

    b["needs"][:] = -4.0                                  # sigmoid(-4) = 0.018 (abstain)
    w["needs"][f["cctv"], need["cctv"]] = 8.0
    w["needs"][f["wifi"], need["wifi_guest"]] = 8.0
    w["needs"][f["upi"], need["upi_pos"]] = 8.0

    b["biz"][:] = -4.0
    for feat, label in (("oov_micro", "other:micro"), ("chemist", "Pharmacy"), ("oov_mfg", "other:mfg"),
                        ("oov_prof", "other:prof")):
        w["biz"][f[feat], 0] = 8.0
        w["bt"][f[feat], bt[label]] = 8.0

    for head, key in (("gst", "gst"), ("udyam", "udyam")):
        b[head][reg["unknown"]] = 4.0                     # unknown wins unless the key word AND yes/no appear
        w[head][f[key], reg["true"]] = 3.0
        w[head][f[key], reg["false"]] = 3.0
        w[head][f["yes"], reg["true"]] = 3.0
        w[head][f["no"], reg["false"]] = 3.0
    w["gst"][f["registered"], reg["true"]] = 6.0

    b["city"][city["none"]] = 5.0
    w["city"][f["lucknow"], city["Lucknow"]] = 10.0
    w["city"][f["indore"], city["Indore"]] = 10.0

    out = {"emb": emb}
    for h in L.ONNX_OUTPUTS:
        out[f"W_{h}"], out[f"b_{h}"] = w[h], b[h]
    return out


def build_graph(weights: dict[str, np.ndarray]) -> onnx.ModelProto:
    inits = [numpy_helper.from_array(a, name=n) for n, a in weights.items()]
    inits += [numpy_helper.from_array(np.array([-1], dtype=np.int64), name="ax_last"),
              numpy_helper.from_array(np.array([1], dtype=np.int64), name="ax_seq")]
    nodes = [
        helper.make_node("Gather", ["emb", "input_ids"], ["tok_emb"], axis=0),              # [B,S,D]
        helper.make_node("Cast", ["attention_mask"], ["mask_f"], to=TensorProto.FLOAT),     # [B,S]
        helper.make_node("Unsqueeze", ["mask_f", "ax_last"], ["mask_3d"]),                  # [B,S,1]
        helper.make_node("Mul", ["tok_emb", "mask_3d"], ["masked"]),
        helper.make_node("ReduceSum", ["masked", "ax_seq"], ["pooled"], keepdims=0),        # [B,D]
    ]
    outputs = []
    for h, n in L.ONNX_OUTPUTS.items():
        nodes.append(helper.make_node("MatMul", ["pooled", f"W_{h}"], [f"mm_{h}"]))
        nodes.append(helper.make_node("Add", [f"mm_{h}", f"b_{h}"], [h]))
        outputs.append(helper.make_tensor_value_info(h, TensorProto.FLOAT, ["batch", n]))
    inputs = [helper.make_tensor_value_info(n, TensorProto.INT64, ["batch", "seq"]) for n in L.ONNX_INPUTS]
    graph = helper.make_graph(nodes, "udyam_nlu_tiny", inputs, outputs, initializer=inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)],
                              producer_name="make_tiny_nlu_model")
    model.ir_version = 8
    onnx.checker.check_model(model)
    return model


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tok, vocab = build_tokenizer()
    tok.save(str(OUT / "tokenizer.json"))
    model = build_graph(build_weights(vocab))
    onnx.save(model, str(OUT / "model.onnx"))
    labels = L.label_spec()
    card = {
        "model_name": "udyam-nlu-tiny-test",
        "version": "test",
        "created_at": "fixture",
        "base_model": None,
        "description": "Hand-wired test model (scripts/make_tiny_nlu_model.py). Not trained; tests only.",
        "labels": labels,
        "label_spec_hash": L.label_spec_hash(labels),
        "thresholds": {"needs": dict.fromkeys(L.NEED_LABELS, 0.5), "biz": 0.5, "bt": 0.5, "gst": 0.5,
                       "udyam": 0.5, "city": 0.5},
        "trust_needs": True,
        "dpdp": "No data: weights are hand-set.",
    }
    card["files"] = {n: {"bytes": (OUT / n).stat().st_size,
                         "sha256": hashlib.sha256((OUT / n).read_bytes()).hexdigest()}
                     for n in ("model.onnx", "tokenizer.json")}
    (OUT / "nlu_model_card.json").write_text(json.dumps(card, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                             encoding="utf-8")
    for n in ("model.onnx", "tokenizer.json", "nlu_model_card.json"):
        print(f"{OUT / n}: {(OUT / n).stat().st_size} bytes")


if __name__ == "__main__":
    main()
