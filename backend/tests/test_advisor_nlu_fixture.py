"""Shape and labelling checks for the held-out NLU benchmark (tests/fixtures/advisor_nlu_eval.json).

The fixture is hand-labelled; these tests keep it well-formed and consistent with the label space in
app.advisor.nlu_labels (SPEC section 6). They never compare gold with what nlu.py extracts: the gold is what
the owner states, and disagreements with the deterministic extractor are what the benchmark measures.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from app.advisor import nlu_labels as L
from app.catalogue import segments as seg

FIXTURES = Path(__file__).parent / "fixtures"
DOC = json.loads((FIXTURES / "advisor_nlu_eval.json").read_text(encoding="utf-8"))
CASES: list[dict] = DOC["cases"]
SCENARIOS = {s["id"]: s for s in json.loads((FIXTURES / "advisor_scenarios.json").read_text(encoding="utf-8"))}

LANGS = {"en", "hi", "hi-Latn", "mr", "gu", "pa", "bn", "ta", "te", "kn", "ml"}
BASE_LANGS = LANGS - {"en", "hi-Latn"}
CATEGORIES = {"scenario", "multi_slot", "bare_reply", "oov_business", "oov_need", "asr_noise", "reg_nuance",
              "abstain_chatter", "abstain_unstated"}
TAGS = {"oov", "hinglish", "code_mixed", "asr", "abstain", "native_digits"}
EXPECTING = ([], ["business_type"], ["employee_count", "num_sites", "city"], ["monthly_budget_inr", "has_gstin"])
GOLD_KEYS = {"business_type", "segment", "canonical", "city", "employee_count", "num_sites", "monthly_budget_inr",
             "has_gstin", "has_udyam", "needs"}
CASE_KEYS = {"id", "lang", "category", "tags", "expecting", "text", "gold", "bundle", "source"}
NUM_SLOTS = ("employee_count", "num_sites", "monthly_budget_inr")
NATIVE_DIGIT = re.compile("[०-९০-৯੦-੯૦-૯୦-୯௦-௯"
                          "౦-౯೦-೯൦-൯]")
KNOWN_LOWER = {c.lower(): c for c in L.CITY_KNOWN}
CANON_LOWER = {b.lower() for b in L.BT_CANONICAL}


def _scenario_text(s: dict) -> str:
    return " ".join(u.strip() for u in s["utterances"]).strip()


def _ids(c: dict) -> str:
    return c["id"]


def test_document_header():
    assert DOC["version"] == 1
    assert isinstance(DOC["description"], str) and DOC["description"].strip()
    assert isinstance(DOC["labeling_rules"], str) and DOC["labeling_rules"].strip()
    assert isinstance(CASES, list)


def test_ids_unique_and_well_formed():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)), [i for i, n in Counter(ids).items() if n > 1]
    assert all(re.fullmatch(r"E\d{3}", i) for i in ids)


@pytest.mark.parametrize("case", CASES, ids=_ids)
def test_case_schema_and_domains(case):
    assert CASE_KEYS <= set(case) <= CASE_KEYS | {"note"}
    assert case["lang"] in LANGS
    assert case["category"] in CATEGORIES
    assert isinstance(case["tags"], list) and set(case["tags"]) <= TAGS
    assert len(case["tags"]) == len(set(case["tags"]))
    assert case["expecting"] in EXPECTING
    assert isinstance(case["text"], str) and case["text"].strip() and case["text"] == case["text"].strip()
    if "note" in case:
        assert isinstance(case["note"], str) and case["note"].strip()

    g = case["gold"]
    assert set(g) == GOLD_KEYS
    for k in NUM_SLOTS:
        v = g[k]
        if isinstance(v, list):
            assert len(v) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in v), (k, v)
            assert v[0] < v[1], (k, v)
        else:
            assert v is None or (isinstance(v, int) and not isinstance(v, bool) and v > 0), (k, v)
    if isinstance(g["monthly_budget_inr"], int):
        assert g["monthly_budget_inr"] >= 100
    for k in ("has_gstin", "has_udyam"):
        assert g[k] is None or isinstance(g[k], bool), k
    assert isinstance(g["needs"], list) and len(g["needs"]) == len(set(g["needs"]))
    assert set(g["needs"]) <= set(L.NEED_LABELS), set(g["needs"]) - set(L.NEED_LABELS)
    assert g["city"] is None or (isinstance(g["city"], str) and g["city"].strip() and g["city"] != "none")


@pytest.mark.parametrize("case", CASES, ids=_ids)
def test_business_labels(case):
    g = case["gold"]
    bt, segment, canon = g["business_type"], g["segment"], g["canonical"]
    if bt is None:
        assert segment is None and canon is None
        return
    assert isinstance(bt, str) and 2 <= len(bt) <= 60
    assert segment in L.SEGMENTS
    if canon is not None:
        assert canon in L.BT_CANONICAL
        assert bt == canon
        assert segment == L.SEGMENT_OF[canon]
    else:
        # A non-canonical description must not just be a canonical type in another case.
        assert bt.lower() not in CANON_LOWER, bt
    # Chain rule: a CHAIN_OF base type said with 2+ sites is labelled as the chain type.
    if canon in L.CHAIN_OF and isinstance(g["num_sites"], int):
        assert g["num_sites"] < 2, f"{canon} with {g['num_sites']} sites should be {L.CHAIN_OF[canon]}"


@pytest.mark.parametrize("case", CASES, ids=_ids)
def test_known_city_spelling(case):
    city = case["gold"]["city"]
    if city is None:
        return
    hit = seg.lookup_city(city)
    if hit:
        assert city == hit["city"], f"use the canonical name {hit['city']!r}, not {city!r}"
    if city.lower() in KNOWN_LOWER:
        assert city == KNOWN_LOWER[city.lower()]


@pytest.mark.parametrize("case", CASES, ids=_ids)
def test_tags_match_category_and_text(case):
    tags = set(case["tags"])
    assert ("abstain" in tags) == case["category"].startswith("abstain")
    if case["category"] == "asr_noise":
        assert "asr" in tags
    if case["lang"] == "hi-Latn":
        assert "hinglish" in tags
    assert ("native_digits" in tags) == bool(NATIVE_DIGIT.search(case["text"]))


def test_coverage_minima():
    assert 130 <= len(CASES) <= 150, len(CASES)
    by_lang = Counter(c["lang"] for c in CASES)
    for lang in BASE_LANGS:
        assert by_lang[lang] >= 10, (lang, by_lang[lang])
    assert by_lang["hi-Latn"] >= 10
    assert by_lang["en"] >= 12
    by_cat = Counter(c["category"] for c in CASES)
    assert set(by_cat) == CATEGORIES, CATEGORIES - set(by_cat)
    assert by_cat["abstain_chatter"] >= 18
    assert sum(1 for c in CASES if "oov" in c["tags"]) >= 20


def test_abstention_share():
    n_abstain = sum(c["category"] in ("abstain_chatter", "abstain_unstated") for c in CASES)
    share = n_abstain / len(CASES)
    assert 0.30 <= share <= 0.40, f"abstention share {share:.3f}"


@pytest.mark.parametrize("case", [c for c in CASES if c["category"] == "abstain_chatter"], ids=_ids)
def test_chatter_gold_is_all_null(case):
    g = case["gold"]
    assert all(g[k] is None for k in GOLD_KEYS - {"needs"}), g
    assert g["needs"] == []


@pytest.mark.parametrize("case", [c for c in CASES if c["category"] == "abstain_unstated"], ids=_ids)
def test_unstated_gold_abstains_on_registration_and_needs(case):
    g = case["gold"]
    assert g["has_gstin"] is None and g["has_udyam"] is None and g["needs"] == []


def test_chatter_includes_mic_checks_small_talk_catches_and_misses():
    from app.advisor import nlu

    chatter = [c for c in CASES if c["category"] == "abstain_chatter"]
    caught = [c for c in chatter if nlu.small_talk(c["text"])]
    missed = [c for c in chatter if not nlu.small_talk(c["text"])]
    assert len(caught) >= 3 and len(missed) >= 3


def test_scenarios_present_with_bundle():
    scen = [c for c in CASES if c["category"] == "scenario"]
    expected = {sid for sid, s in SCENARIOS.items() if _scenario_text(s)}
    by_src = {c["source"]: c for c in scen}
    assert len(by_src) == len(scen), "duplicate scenario source"
    assert set(by_src) == expected
    for sid, c in by_src.items():
        s = SCENARIOS[sid]
        assert c["text"] == _scenario_text(s), sid
        assert c["lang"] == s["language"], sid
        assert c["expecting"] == [], sid
        e = s["expect"]
        want = {"segment": e["segment"], "must_include": e.get("must_include", []),
                "must_exclude": e.get("must_exclude", []), "must_block": e.get("must_block", [])}
        want.update(BUNDLE_OVERRIDES.get(sid, {}))
        assert c["bundle"] == want, sid


# Where the joined scenario text states less than the scenario profile did, its bundle follows the text (see the
# case's note): S15 only asks for backup internet; UPI is already in use, so P19 is not required.
BUNDLE_OVERRIDES: dict[str, dict] = {"S15": {"must_include": ["P01", "P09"]}}


def test_non_scenario_cases_have_no_bundle_or_source():
    for c in CASES:
        if c["category"] != "scenario":
            assert c["bundle"] is None and c["source"] is None, c["id"]
