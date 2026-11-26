"""Pure (numpy / stdlib) parts of scripts/train_advisor_nlu.py: label encoding, batching, threshold tuning,
decoded metrics, trust_needs, vocabulary restriction and the model card. No torch needed (app venv)."""

from __future__ import annotations

import json
import random

import numpy as np
import pytest

from app.advisor import nlu_labels as L
from scripts import train_advisor_nlu as T

N_NEEDS = len(L.NEED_LABELS)


def _lab(business=None, city=None, gst=None, udyam=None, needs=()):
    return {"business": business, "city": city, "has_gstin": gst, "has_udyam": udyam, "needs": list(needs)}


# --- labels / batching -------------------------------------------------------------------------------------------
def test_encode_labels_maps_every_head():
    tag = L.NEED_LABELS[3]
    e = T.encode_labels(_lab("Pharmacy", "Lucknow", True, False, [tag]))
    assert e["biz"] == 1.0 and e["bt"] == L.BT_LABELS.index("Pharmacy")
    assert e["city"] == L.CITY_LABELS.index("Lucknow")
    assert L.REG_LABELS[e["gst"]] == "true" and L.REG_LABELS[e["udyam"]] == "false"
    assert e["needs"].shape == (N_NEEDS,) and e["needs"][3] == 1.0 and e["needs"].sum() == 1.0


def test_encode_labels_abstention_and_unknown_label():
    e = T.encode_labels(_lab())
    assert e["biz"] == 0.0 and e["bt"] == T.IGNORE
    assert L.CITY_LABELS[e["city"]] == "none" and L.REG_LABELS[e["gst"]] == "unknown"
    assert e["needs"].sum() == 0
    with pytest.raises(KeyError):
        T.encode_labels(_lab("Spaceship yard"))


def test_stack_targets_shapes():
    tg = T.stack_targets([{"labels": _lab("Bakery")}, {"labels": _lab()}])
    assert tg["needs"].shape == (2, N_NEEDS)
    assert tg["bt"].tolist() == [L.BT_LABELS.index("Bakery"), T.IGNORE]


def test_bucket_batches_cover_every_index_once_and_are_deterministic():
    rng_lengths = random.Random(0)
    lengths = [rng_lengths.randint(3, 120) for _ in range(1000)]
    a = T.bucket_batches(lengths, 32, random.Random(13), bucket_mult=4)
    b = T.bucket_batches(lengths, 32, random.Random(13), bucket_mult=4)
    assert a == b
    flat = sorted(i for batch in a for i in batch)
    assert flat == list(range(1000))
    assert all(len(batch) <= 32 for batch in a)
    # inside a bucket batches are length-sorted -> little padding
    spread = np.mean([max(lengths[i] for i in bt) - min(lengths[i] for i in bt) for bt in a])
    assert spread < 30
    ev = T.bucket_batches(lengths, 32, None)
    assert [lengths[i] for bt in ev for i in bt] == sorted(lengths)


# --- thresholds --------------------------------------------------------------------------------------------------
def test_threshold_grid_floor_and_order():
    g = T.threshold_grid(0.5)
    assert g[0] >= 0.5 - 1e-9 and np.all(np.diff(g) > 0) and g[-1] >= 0.999


def test_tune_needs_respects_fp_budget_on_empty():
    rng = np.random.default_rng(0)
    n = 2000
    gold = np.zeros((n, N_NEEDS), dtype=np.float32)
    gold[:600, 0] = 1  # tag 0 present in 600 examples; the rest have no needs at all (gold [])
    probs = rng.uniform(0, 0.3, size=(n, N_NEEDS))
    probs[:600, 0] = rng.uniform(0.6, 1.0, size=600)
    probs[600:, 0] = rng.uniform(0.0, 0.85, size=n - 600)  # negatives reach up to 0.85
    th = T.tune_needs_thresholds(probs, gold, max_fp_on_empty=0.005, floor=0.5)
    assert set(th) == set(L.NEED_LABELS)
    assert all(v >= 0.5 for v in th.values())
    fired = probs >= np.array([th[t] for t in L.NEED_LABELS])[None, :]
    empty = gold.sum(1) == 0
    assert fired[empty].any(axis=1).mean() <= 0.005
    assert th[L.NEED_LABELS[0]] >= 0.8  # had to climb above most negatives


def test_tune_needs_global_union_budget():
    # every tag individually fires on 0.4% of the empties, but on different examples -> union 8% -> must tighten
    n = 5000
    gold = np.zeros((n, N_NEEDS), dtype=np.float32)
    probs = np.full((n, N_NEEDS), 0.1)
    for j in range(N_NEEDS):
        probs[j * 20:(j * 20) + 20, j] = 0.7  # 20/5000 = 0.4% per tag
    th = T.tune_needs_thresholds(probs, gold, max_fp_on_empty=0.005, floor=0.5)
    fired = probs >= np.array([th[t] for t in L.NEED_LABELS])[None, :]
    assert fired.any(axis=1).mean() <= 0.005


def test_tune_biz_threshold_caps_positive_rate_on_negatives():
    rng = np.random.default_rng(1)
    y = np.r_[np.ones(500), np.zeros(1500)]
    p = np.r_[rng.uniform(0.4, 1.0, 500), rng.uniform(0.0, 0.7, 1500)]
    t = T.tune_biz_threshold(p, y, max_pos_on_neg=0.01)
    assert ((p >= t) & (y == 0)).sum() / 1500 <= 0.01
    assert t >= 0.5


def test_tune_bt_threshold_lowest_with_precision():
    k = L.BT_LABELS.index("Pharmacy")
    probs = np.zeros((100, len(L.BT_LABELS)))
    gold = np.full(100, k)
    probs[:, k] = 0.9  # 90 confident and right
    wrong = L.BT_LABELS.index("Bakery")
    probs[90:, k] = 0.0
    probs[90:, wrong] = 0.6  # 10 wrong but less confident
    t = T.tune_bt_threshold(probs, gold, min_precision=0.95)
    assert 0.6 < t <= 0.9


def test_tune_reg_and_city_thresholds():
    n = 1000
    gold = np.zeros(n, dtype=np.int64)  # unknown
    gold[:200] = L.REG_LABELS.index("true")
    probs = np.zeros((n, 3))
    probs[:, 0] = 0.9
    probs[:, 1] = 0.1
    probs[:200] = [0.05, 0.95, 0.0]
    probs[200:220] = [0.3, 0.7, 0.0]  # 20 / 800 unknowns would leak at t <= 0.7
    t = T.tune_reg_threshold(probs, gold, max_nonnull_on_unknown=0.005)
    assert 0.7 < t <= 0.95

    city_gold = np.full(n, T.CITY_NONE)
    city_gold[:100] = L.CITY_LABELS.index("Pune") if "Pune" in L.CITY_LABELS else 0
    cp = np.zeros((n, len(L.CITY_LABELS)))
    cp[:, T.CITY_NONE] = 1.0
    cp[:100, T.CITY_NONE] = 0.0
    cp[:100, city_gold[0]] = 0.97
    cp[100:110, T.CITY_NONE] = 0.4
    cp[100:110, city_gold[0]] = 0.6  # 10 false cities at 0.6
    t = T.tune_city_threshold(cp, city_gold, min_precision=0.98)
    assert 0.6 < t <= 0.97


# --- decode / metrics ----------------------------------------------------------------------------------------------
def _probs(n):
    return {"needs": np.zeros((n, N_NEEDS)), "biz": np.zeros(n), "bt": np.full((n, len(L.BT_LABELS)), 1e-3),
            "gst": np.tile([0.9, 0.05, 0.05], (n, 1)), "udyam": np.tile([0.9, 0.05, 0.05], (n, 1)),
            "city": np.eye(len(L.CITY_LABELS))[[T.CITY_NONE] * n]}


THR = {"needs": {t: 0.5 for t in L.NEED_LABELS}, "biz": 0.5, "bt": 0.8, "gst": 0.6, "udyam": 0.6, "city": 0.6}


def test_decide_canonical_vs_segment_fallback():
    p = _probs(3)
    k = L.BT_LABELS.index("Pharmacy")
    p["biz"][:] = [0.9, 0.9, 0.1]
    p["bt"][0, k] = 0.95  # confident canonical
    p["bt"][1, k] = 0.5   # argmax canonical but below bt threshold -> segment fallback
    d = T.decide(p, THR)
    assert d["bt"][0] == k
    assert d["bt"][1] == -2 - L.SEGMENTS.index(L.SEGMENT_OF["Pharmacy"])
    assert d["bt"][2] == -1


def test_head_metrics_perfect_and_hallucination():
    tag = 2
    ex = [{"labels": _lab("Pharmacy", "Lucknow", True, None, [L.NEED_LABELS[tag]])}, {"labels": _lab()}]
    tg = T.stack_targets(ex)
    p = _probs(2)
    p["needs"][0, tag] = 0.9
    p["biz"][0] = 0.9
    p["bt"][0, L.BT_LABELS.index("Pharmacy")] = 0.99
    p["gst"][0] = [0.0, 1.0, 0.0]
    p["city"][0] = np.eye(len(L.CITY_LABELS))[L.CITY_LABELS.index("Lucknow")]
    m = T.head_metrics(p, tg, THR)
    assert m["needs"]["f1"] == 1.0 and m["needs"]["fp_rate_on_empty"] == 0.0
    assert m["biz"]["f1"] == 1.0 and m["bt"]["decoded_acc"] == 1.0 and m["bt"]["canonical_precision"] == 1.0
    assert m["gst"]["f1"] == 1.0 and m["city"]["f1"] == 1.0 and m["udyam"]["nonnull_rate_on_null"] == 0.0
    assert T.trust_needs_from(m) is True
    p["needs"][1, 5] = 0.99  # a need on the abstention example
    m2 = T.head_metrics(p, tg, THR)
    assert m2["needs"]["fp_rate_on_empty"] == 1.0
    assert T.trust_needs_from(m2) is False


def test_decision_agreement():
    a = _probs(4)
    b = {k: v.copy() for k, v in a.items()}
    b["needs"][0, 0] = 0.9
    agr = T.decision_agreement(a, b, THR)
    assert agr["needs"] == 0.75 and agr["biz"] == 1.0 and set(agr) == set(L.ONNX_OUTPUTS)


def test_logits_to_probs_ranges():
    n = 3
    lg = {h: np.random.default_rng(0).normal(size=(n, w)) for h, w in L.ONNX_OUTPUTS.items()}
    p = T.logits_to_probs(lg)
    assert p["biz"].shape == (n,)
    assert np.allclose(p["bt"].sum(1), 1, atol=1e-5) and np.all((p["needs"] > 0) & (p["needs"] < 1))


# --- vocabulary restriction ------------------------------------------------------------------------------------------
def _toy_tokenizer():
    vocab = [["<s>", 0.0], ["<pad>", 0.0], ["</s>", 0.0], ["<unk>", 0.0], ["▁hello", -1.0], ["▁你好", -2.0],
             ["▁दुकान", -3.0], ["🙏", -4.0], ["Ж", -5.0], ["<mask>", 0.0]]
    return {
        "version": "1.0", "truncation": {"max_length": 5}, "padding": None,
        "added_tokens": [{"id": i, "content": c, "single_word": False, "lstrip": False, "rstrip": False,
                          "normalized": False, "special": True} for i, c in
                         ((0, "<s>"), (1, "<pad>"), (2, "</s>"), (3, "<unk>"), (9, "<mask>"))],
        "normalizer": None, "pre_tokenizer": None, "decoder": None,
        "post_processor": {"type": "TemplateProcessing", "single": [], "pair": [],
                           "special_tokens": {"<s>": {"id": "<s>", "ids": [0], "tokens": ["<s>"]},
                                              "</s>": {"id": "</s>", "ids": [2], "tokens": ["</s>"]}}},
        "model": {"type": "Unigram", "unk_id": 3, "vocab": vocab},
    }


def test_select_vocab_keeps_specials_indic_latin_emoji():
    tok = _toy_tokenizer()
    keep = T.select_vocab([p for p, _ in tok["model"]["vocab"]], [0, 1, 2, 3, 9])
    assert keep == [0, 1, 2, 3, 4, 6, 7, 9]  # drops CJK and Cyrillic


def test_prune_tokenizer_json_renumbers_ids():
    tok = _toy_tokenizer()
    keep = [0, 1, 2, 3, 4, 6, 7, 9]
    out = T.prune_tokenizer_json(tok, keep)
    assert [p for p, _ in out["model"]["vocab"]] == ["<s>", "<pad>", "</s>", "<unk>", "▁hello", "▁दुकान", "🙏", "<mask>"]
    assert out["model"]["unk_id"] == 3
    assert {a["content"]: a["id"] for a in out["added_tokens"]}["<mask>"] == 7
    assert out["post_processor"]["special_tokens"]["</s>"]["ids"] == [2]
    assert out["truncation"] is None
    assert tok["model"]["vocab"][5][0] == "▁你好"  # input untouched
    with pytest.raises(ValueError):
        T.prune_tokenizer_json(tok, [0, 1, 2, 4])  # unk dropped


def test_pruned_tokenizer_loads_in_tokenizers_if_available(tmp_path):
    tokenizers = pytest.importorskip("tokenizers")
    tok = _toy_tokenizer()
    tok["post_processor"] = None
    src = tmp_path / "tok.json"
    src.write_text(json.dumps(tok, ensure_ascii=False), encoding="utf-8")
    keep = T.build_pruned_tokenizer(src, tmp_path / "out.json")
    t = tokenizers.Tokenizer.from_file(str(tmp_path / "out.json"))
    assert t.get_vocab_size() == len(keep)
    assert t.token_to_id("<pad>") == 1


# --- card ------------------------------------------------------------------------------------------------------------
MANIFEST = {"files": {"train.jsonl": {"lines": 10, "sha256": "a" * 64}, "val.jsonl": {"lines": 2, "sha256": "b" * 64},
                      "test.jsonl": {"lines": 2, "sha256": "c" * 64}},
            "by_lang": {"en": 14}, "abstain": {"share": 0.37}, "seed": 13, "label_spec_hash": L.label_spec_hash(),
            "lexical_holdout": {"pct": 10}, "leak_drops": {"total": 5}, "generator_version": "x"}


def test_build_card_has_contract_fields():
    card = T.build_card(thresholds=THR, metrics={"val": {}, "test": {}}, trust_needs=False, manifest=MANIFEST,
                        training={"seed": 13}, quantization={"method": "dynamic"},
                        files={"model.onnx": {"bytes": 1, "sha256": "d" * 64}},
                        latency={"cpu_threads": 1, "p50_ms": 1.0, "p95_ms": 2.0, "n": 300}, rss_mb=200.0,
                        created_at="2026-11-26T00:00:00+00:00")
    for k in ("model_name", "version", "created_at", "base_model", "base_revision", "labels", "label_spec_hash",
              "thresholds", "trust_needs", "metrics", "dataset", "training", "quantization", "files", "latency",
              "rss_mb", "dpdp"):
        assert k in card, k
    assert card["labels"] == L.label_spec() and card["label_spec_hash"] == L.label_spec_hash(card["labels"])
    assert set(card["thresholds"]["needs"]) == set(L.NEED_LABELS)
    assert card["dataset"]["sha256"]["train.jsonl"] == "a" * 64 and card["dataset"]["sizes"]["train"] == 10
    assert card["dataset"]["abstain_share"] == 0.37
    assert "synthetic" in card["dpdp"] and "PII" in card["dpdp"]
    assert card["base_revision"] == "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    json.dumps(card)


def test_build_card_rejects_missing_thresholds_and_foreign_spec():
    bad = {**THR, "needs": {L.NEED_LABELS[0]: 0.5}}
    with pytest.raises(ValueError):
        T.build_card(thresholds=bad, metrics={}, trust_needs=False, manifest=MANIFEST, training={},
                     quantization={}, files={}, latency=None, rss_mb=None)
    with pytest.raises(ValueError):
        T.build_card(thresholds=THR, metrics={}, trust_needs=False, manifest={**MANIFEST, "label_spec_hash": "x"},
                     training={}, quantization={}, files={}, latency=None, rss_mb=None)
