"""Synthetic NLU dataset builder (scripts/build_nlu_dataset.py) and its content modules. Fast: small builds only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.advisor import nlu_labels as L
from scripts import build_nlu_dataset as B
from scripts.nlu_data import schema

LANGS = ["en", "hi", "hi_latn"]  # the modules this suite owns; other languages are built by the full run
SMALL = 160
MISSING_FIXTURE = Path("tests/fixtures/__no_such_fixture__.json")


def _rows(out: Path) -> list[dict]:
    rows = []
    for s in B.SPLITS:
        rows += [json.loads(line) for line in (out / f"{s}.jsonl").read_text(encoding="utf-8").splitlines()]
    return rows


@pytest.fixture(scope="module")
def small_build(tmp_path_factory) -> tuple[Path, dict]:
    out = tmp_path_factory.mktemp("nlu_ds")
    manifest = B.build(out, langs=LANGS, target_per_lang=SMALL, fixture=MISSING_FIXTURE)
    return out, manifest


@pytest.mark.parametrize("code", LANGS)
def test_content_module_is_valid(code):
    assert schema.validate(schema.load(code)) == []


def test_build_is_byte_identical(tmp_path, small_build):
    out1, m1 = small_build
    m2 = B.build(tmp_path / "again", langs=LANGS, target_per_lang=SMALL, fixture=MISSING_FIXTURE)
    for name in ("train.jsonl", "val.jsonl", "test.jsonl", "manifest.json"):
        a = hashlib.sha256((out1 / name).read_bytes()).hexdigest()
        b = hashlib.sha256((tmp_path / "again" / name).read_bytes()).hexdigest()
        assert a == b, name
    assert m1["files"] == m2["files"]


def test_rows_have_the_contract_shape(small_build):
    out, m = small_build
    rows = _rows(out)
    assert len(rows) == m["totals"]["all"] > 0
    assert len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert set(r) == {"id", "lang", "family", "split", "source", "text", "labels"}
        assert r["source"] in {"frame", "bare", "negative", "distractor", "distill"}
        assert set(r["labels"]) == {"business", "city", "has_gstin", "has_udyam", "needs"}
        assert r["text"].strip()
    assert {r["lang"] for r in rows} == {"en", "hi", "hi-Latn"}


def test_every_label_is_in_the_label_space(small_build):
    rows = _rows(small_build[0])
    for r in rows:
        lab = r["labels"]
        assert lab["business"] is None or lab["business"] in L.BT_LABELS
        assert lab["city"] is None or lab["city"] in L.CITY_KNOWN
        assert lab["has_gstin"] in (True, False, None)
        assert lab["has_udyam"] in (True, False, None)
        assert all(t in L.NEED_LABELS for t in lab["needs"])
        assert lab["needs"] == B.sort_needs(lab["needs"])


def test_no_family_spans_splits(small_build):
    rows = _rows(small_build[0])
    split_of_family: dict[str, str] = {}
    for r in rows:
        assert split_of_family.setdefault(r["family"], r["split"]) == r["split"], r["family"]
        assert B.split_of(r["family"]) == r["split"]
    assert {r["split"] for r in rows} == set(B.SPLITS)


def test_abstain_share_at_least_30_percent(small_build):
    out, m = small_build
    rows = _rows(out)
    share = sum(B.is_abstain(r["labels"]) for r in rows) / len(rows)
    assert share >= 0.30
    assert m["abstain"]["share"] == round(share, 4)
    assert all(v >= 0.30 for v in m["abstain"]["by_lang"].values())


def test_no_duplicate_texts(small_build):
    rows = _rows(small_build[0])
    keys = [B.leak_norm(r["text"]) for r in rows]
    assert len(set(keys)) == len(keys)


def test_leak_guard_unit():
    g = B.LeakGuard(["Hello, can you hear me? I run a small bakery in Pune."])
    assert g.hit("hello can you hear me i run a small bakery in pune")  # exact after normalisation
    assert g.hit("Hello, can you hear me? I run a small bakery in Pune!!")
    assert g.hit("hello can you hear me, i run a small bakery at pune")  # near duplicate (Jaccard >= 0.8)
    assert not g.hit("we have a pharmacy in Delhi")
    assert not B.LeakGuard([]).hit("anything")


def test_leak_guard_drops_injected_fixture_texts(tmp_path):
    en = schema.load("en")
    injected = [en.NEGATIVES[0], en.NEGATIVES[5], en.REG_DISTRACTORS[1]]
    fx = tmp_path / "fixture.json"
    fx.write_text(json.dumps({"version": 1, "cases": [{"id": f"E{i}", "text": t} for i, t in enumerate(injected)]}),
                  encoding="utf-8")
    m = B.build(tmp_path / "out", langs=["en"], target_per_lang=SMALL, fixture=fx)
    texts = {B.leak_norm(r["text"]) for r in _rows(tmp_path / "out")}
    for t in injected:
        assert B.leak_norm(t) not in texts
    assert m["leak_drops"]["total"] >= len(injected)
    assert m["fixture"] == {"path": str(fx), "status": "ok", "texts": len(injected)}


def test_partial_and_missing_fixture(tmp_path):
    fx = tmp_path / "half.json"
    fx.write_text('{"version": 1, "cases": [{"id": "E1", "text": "hello there \\"friend\\""}, {"id": "E2", "te',
                  encoding="utf-8")
    texts, status = B.load_fixture_texts(fx)
    assert status == "partial" and texts == ['hello there "friend"']
    assert B.load_fixture_texts(tmp_path / "nope.json") == ([], "missing")


def test_missing_module_is_skipped():
    mods, report = B.load_modules(["en", "zz"], allow_invalid=False)
    assert [m.LANG for m in mods] == ["en"]
    assert report["zz"]["status"] == "skipped"


def test_chain_rule():
    assert B.apply_chain("Pharmacy", 3) == "Pharmacy chain"
    assert B.apply_chain("Gym", 2) == "Gym chain"
    assert B.apply_chain("Kirana store", 5) == "Kirana store"
    assert B.apply_chain("Pharmacy", None) == "Pharmacy"
    assert B.apply_chain("other:micro", 2) == "other:micro"
    assert B.apply_chain("other:micro", 3) == "other:multi"


def test_chain_rule_applied_in_frames():
    ld = B.LangData(schema.load("en"))
    rng = B.rng_for("t")
    for _ in range(300):
        _, lab = B.render_frame(ld, "Our {bt}, {sites}.", rng, "train")
        assert lab["business"] not in L.CHAIN_OF  # every {sites} draw is >= 2


def test_lexical_holdout_only_in_test():
    ld = B.LangData(schema.load("en"))
    held = {p for v in ld.bt_held.values() for p in v}
    assert held, "expected some held-out phrases"
    rng = B.rng_for("holdout")
    for split in ("train", "val"):
        assert all(ld.pick_bt(rng, split)[1] not in held for _ in range(2000))
    assert any(ld.pick_bt(rng, "test")[1] in held for _ in range(2000))
    assert all(ld.bt_seen[b] for b in ld.bt_labels)


def test_number_rendering_uses_native_digits_and_words():
    ld = B.LangData(schema.load("hi"))
    rng = B.rng_for("nums")
    seen = {ld.render_num(rng, 5) for _ in range(200)}
    assert "5" in seen and "५" in seen and ({"पांच", "पाँच"} & seen)
    assert "पाच" not in seen  # Marathi spelling stays out of Hindi
    en = B.LangData(schema.load("en"))
    assert {en.render_num(rng, 3) for _ in range(100)} >= {"3", "three"}


# ---------------------------------------------------------------------------
# Distillation with a fake teacher
# ---------------------------------------------------------------------------
class FakeTeacher:
    name = "fake"
    model = "fake-1"

    def __init__(self, paraphrases: dict[str, list[str]], labels: dict[str, dict]) -> None:
        self.paraphrases, self.labels, self.calls = paraphrases, labels, 0

    def complete_json(self, system, messages, json_schema, timeout=None):
        self.calls += 1
        text = messages[-1]["content"]
        if "variants" in json_schema["properties"]:
            return {"variants": self.paraphrases[text]}
        base = {"business_type": None, "city": None, "employee_count": None, "num_sites": None, "has_gstin": None,
                "has_udyam": None, "monthly_budget_inr": None, "current_internet": None, "needs": []}
        return {**base, **self.labels[text]}


class BrokenTeacher(FakeTeacher):
    def complete_json(self, *a, **k):
        raise RuntimeError("no network")


SEED = "I run a pharmacy in Pune and we have GST, need CCTV"
GOOD = "my medical store is in Pune, GST registered, want cameras"
NO_EVIDENCE = "chemist shop in Pune, all taxes paid, want cameras"
WRONG = "a bakery in Pune with GST, want cameras"
CHAIN_GOOD = "we run the chemist shop in Pune, GST is there, want cameras installed"


def _seed_example() -> dict:
    labels = {"business": "Pharmacy", "city": "Pune", "has_gstin": True, "has_udyam": None, "needs": ["cctv"]}
    return {"lang": "en", "family": "en/f/f99", "split": B.split_of("en/f/f99"), "source": "frame", "text": SEED,
            "labels": labels}


def _fake() -> FakeTeacher:
    return FakeTeacher(
        {SEED: [GOOD, NO_EVIDENCE, WRONG]},
        {GOOD: {"business_type": "Pharmacy", "city": "Pune", "has_gstin": True, "needs": ["cctv"]},
         NO_EVIDENCE: {"business_type": "Pharmacy", "city": "Pune", "has_gstin": True, "needs": ["cctv"]},
         WRONG: {"business_type": "Bakery", "city": "Pune", "has_gstin": True, "needs": ["cctv"]}},
    )


def test_distill_keeps_only_agreeing_variants(tmp_path):
    seed = _seed_example()
    col = B.Collector(B.LeakGuard([]))
    stats = B.distill([seed], _fake(), n_per_lang=5, seed=13, cache_dir=tmp_path / "cache", col=col)
    assert [e["text"] for e in col.examples] == [GOOD]
    kept = col.examples[0]
    assert kept["source"] == "distill" and kept["family"] == seed["family"] and kept["split"] == seed["split"]
    assert kept["labels"] == seed["labels"]
    assert stats["kept"] == 1 and stats["dropped_guard"] == 1 and stats["dropped_mismatch"] == 1
    assert len(list((tmp_path / "cache").glob("*.json"))) == 4  # 1 paraphrase + 3 labelling requests

    # Second run is served from the cache: a broken teacher changes nothing.
    col2 = B.Collector(B.LeakGuard([]))
    stats2 = B.distill([seed], BrokenTeacher({}, {}), n_per_lang=5, seed=13, cache_dir=tmp_path / "cache", col=col2)
    assert [e["text"] for e in col2.examples] == [GOOD]
    assert stats2["cache_hits"] == 4 and stats2["teacher_calls"] == 0


def test_distill_maps_teacher_business_to_label_space():
    assert B._map_business("Pharmacy", None) == "Pharmacy"
    assert B._map_business("medical store", 3) == "Pharmacy chain"
    assert B._map_business("gym", None) == "Gym"
    assert B._map_business("Car garage", None) == "other:micro"
    assert B._map_business(None, None) is None
    lab, why = B.teacher_labels({"business_type": "Kirana store", "city": "Bombay", "needs": ["wifi_guest", "cctv"]},
                                "kirana store in bombay")
    assert why == "ok" and lab == {"business": "Kirana store", "city": "Mumbai", "has_gstin": None,
                                   "has_udyam": None, "needs": ["cctv", "wifi_guest"]}
    assert B.teacher_labels({"has_udyam": True}, "we are registered")[1] == "guard"


def test_distill_through_build(tmp_path):
    teacher = _fake()
    m = B.build(tmp_path / "out", langs=["en"], target_per_lang=40, fixture=MISSING_FIXTURE, teacher=teacher,
                distill_n=0)
    assert m["distill"] is None and teacher.calls == 0


def test_teacher_without_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        B.make_teacher("anthropic")


def test_every_trainable_phrase_is_covered_in_train(small_build):
    # Labels are drawn before phrases, so without the coverage pass a label with many phrases left some of them
    # with no training example at all ("tyre shop" seen only inside "chain of tyre shops").
    out, _ = small_build
    rows = [json.loads(line) for line in (out / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    for code in LANGS:
        ld = B.LangData(schema.load(code))
        texts = [B.leak_norm(r["text"]) for r in rows if r["lang"] == ld.tag]
        counts = [sum(1 for t in texts if B.leak_norm(p) in t) for ps in ld.bt_seen.values() for p in ps]
        assert min(counts) >= 1, code
        assert sum(c >= B.MIN_PHRASE_TRAIN for c in counts) / len(counts) >= 0.99, code


def test_same_negative_sentence_shares_a_split_across_languages():
    assert B.split_of("en/n/abc123") == B.split_of("hi-Latn/n/abc123") == B.split_of("mr/n/abc123")
    assert B.split_of("en/d/ff00aa") == B.split_of("ta/d/ff00aa")


def test_held_out_phrase_inside_a_seen_phrase_is_trained():
    from scripts.nlu_data import schema

    for code in schema.LANG_CODES:
        ld = B.LangData(schema.load(code))
        seen = [B.leak_norm(p) for ps in ld.bt_seen.values() for p in ps]
        for ps in ld.bt_held.values():
            for p in ps:
                n = B.leak_norm(p)
                assert not any(n in q and n != q for q in seen), (code, p)
