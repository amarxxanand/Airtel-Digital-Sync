"""Advisor NLU benchmark: metric definitions, the harness end to end (provider none + fakes), --check gates and the
GET /api/v1/advisor/benchmark route. Fast (no model, no network)."""

from __future__ import annotations

import json

import pytest

from app.advisor.llm.base import BaseProvider
from app.core.config import get_settings
from scripts import eval_advisor_nlu as ev

API = "/api/v1/advisor"
NULL_GOLD = {"business_type": None, "segment": None, "canonical": None, "city": None, "employee_count": None,
             "num_sites": None, "monthly_budget_inr": None, "has_gstin": None, "has_udyam": None, "needs": []}


def gold(**kw):
    return {**NULL_GOLD, **kw}


def case(cid, text="placeholder text", category="multi_slot", lang="en", tags=(), bundle=None, **g):
    c = {"id": cid, "lang": lang, "category": category, "tags": list(tags), "expecting": [], "text": text,
         "gold": gold(**g)}
    if bundle:
        c["bundle"] = bundle
    return c


def row(cid, pred, turn_ms=1.0, provider_ms=None):
    return {"id": cid, "small_talk": None, "llm_used": provider_ms is not None, "raw": pred, "turn_ms": turn_ms,
            "provider_ms": provider_ms, "provider_calls": int(provider_ms is not None), "provider_errors": 0,
            "cached_calls": 0}


def score(cases, rows, ref_rows=None):
    sigs = {c["id"]: ev.bundle_signature(ev.gold_profile_slots(c["gold"])) for c in cases}
    metrics, _ = ev.score_provider(cases, rows, ref_rows, sigs)
    return metrics


# --- fixture -------------------------------------------------------------------------------------
def test_fixture_loads():
    fx = ev.load_fixture()
    cases = fx["cases"]
    assert 130 <= len(cases) <= 150
    assert len({c["id"] for c in cases}) == len(cases)
    assert len(fx["_sha256"]) == 64
    info = ev.fixture_info(fx, cases)
    assert info["cases"] == len(cases) and set(info["languages"]) >= {"en", "hi", "hi-Latn", "ta"}
    assert 0.25 <= info["abstain_share"] <= 0.45
    assert ev.select_cases(cases, ["ta"], None) and all(c["lang"] == "ta" for c in ev.select_cases(cases, ["ta"]))
    assert len(ev.select_cases(cases, None, 5)) == 5


# --- scalar slots ----------------------------------------------------------------------------------
def test_scalar_counts():
    g = gold(employee_count=5, city="Bengaluru")
    assert ev.scalar_outcome("employee_count", g, 5) == {"tp": 1, "fp": 0, "fn": 0, "exact": 1}
    assert ev.scalar_outcome("employee_count", g, 6) == {"tp": 0, "fp": 1, "fn": 1, "exact": 0}
    assert ev.scalar_outcome("employee_count", g, None) == {"tp": 0, "fp": 0, "fn": 1, "exact": 0}
    assert ev.scalar_outcome("num_sites", g, 2) == {"tp": 0, "fp": 1, "fn": 0, "exact": 0}
    assert ev.scalar_outcome("num_sites", g, None) == {"tp": 0, "fp": 0, "fn": 0, "exact": 1}
    assert ev.scalar_outcome("city", g, "Bangalore")["tp"] == 1  # canonical name
    assert ev.scalar_outcome("city", g, "Mysuru")["fp"] == 1
    assert ev.scalar_outcome("has_gstin", gold(has_gstin=False), False)["tp"] == 1
    assert ev.scalar_outcome("has_gstin", gold(has_gstin=False), True) == {"tp": 0, "fp": 1, "fn": 1, "exact": 0}


def test_number_ranges():
    g = gold(employee_count=[4, 5], monthly_budget_inr=[2000, 3000])
    assert ev.slot_matches("employee_count", g, 4) and ev.slot_matches("employee_count", g, 5)
    assert not ev.slot_matches("employee_count", g, 6)
    assert ev.slot_matches("monthly_budget_inr", g, 2500) and not ev.slot_matches("monthly_budget_inr", g, 1999)
    assert not ev.number_matches(5, True)  # booleans are not numbers
    assert ev.gold_profile_slots(g)["employee_count"] == 5  # midpoint 4.5 rounds half up
    assert ev.gold_profile_slots(g)["monthly_budget_inr"] == 2500


def test_business_match_by_canonical_and_by_segment():
    canon = gold(business_type="Pharmacy", canonical="Pharmacy", segment="micro")
    assert ev.business_matches(canon, "Chemist shop")  # classify_detail -> Pharmacy
    assert not ev.business_matches(canon, "Car garage")  # micro, but not the canonical type
    free = gold(business_type="Garment factory", canonical=None, segment="mfg")
    assert ev.business_matches(free, "Garment factory")
    assert not ev.business_matches(free, "Law firm")  # prof != mfg
    assert not ev.business_matches(free, None)
    assert ev.scalar_outcome("business_type", gold(), "Pharmacy") == {"tp": 0, "fp": 1, "fn": 0, "exact": 0}


# --- needs, pooled F1 --------------------------------------------------------------------------------
def test_needs_micro_macro_and_pooled_f1():
    cases = [case("A", needs=["cctv", "upi_pos"]), case("B", city="Pune")]
    rows = [row("A", {"needs": ["cctv", "wifi_guest"]}), row("B", {"city": "Pune"})]
    m = score(cases, rows)
    assert m["needs"]["micro"] == {"precision": 0.5, "recall": 0.5, "f1": 0.5, "tp": 1, "fp": 1, "fn": 1}
    assert m["needs"]["macro_f1"] == pytest.approx(round(1 / 3, 4))  # cctv 1.0, upi_pos 0, wifi_guest 0
    assert m["needs"]["exact_set_rate"] == 0.5
    assert m["slots"]["city"]["tp"] == 1 and m["slots"]["city"]["f1"] == 1.0
    # pooled: city TP + needs (1 TP, 1 FP, 1 FN) -> tp 2, fp 1, fn 1
    assert m["slot_micro"]["tp"] == 2 and m["slot_micro"]["fp"] == 1 and m["slot_micro"]["fn"] == 1
    assert m["slot_micro_f1"] == pytest.approx(round(4 / 6, 4))


def test_oov_subset_and_groups():
    cases = [case("A", tags=["oov"], lang="hi-Latn", city="Pune"), case("B", lang="hi", city="Delhi")]
    rows = [row("A", {}), row("B", {"city": "Delhi"})]
    m = score(cases, rows)
    assert m["oov"]["cases"] == 1 and m["oov"]["slot_micro_f1"] == 0.0
    assert m["slot_micro_f1"] == pytest.approx(round(2 / 3, 4))
    assert set(m["by_lang"]) == {"hi", "hi-Latn"} and set(m["by_base_lang"]) == {"hi"}
    assert m["by_base_lang"]["hi"]["cases"] == 2


# --- hallucination / chatter -------------------------------------------------------------------------
def test_hallucination_and_model_added():
    cases = [case("A", category="abstain_unstated", city="Pune"), case("B", category="abstain_unstated"),
             case("C", has_gstin=True, needs=["cctv"]), case("D", category="abstain_unstated")]
    ref = [row("A", {"city": "Pune", "has_gstin": True}), row("B", {"needs": ["upi_pos"]}),
           row("C", {"has_gstin": True}), row("D", {})]
    pred = [row("A", {"city": "Pune", "has_gstin": True, "has_udyam": False}),
            row("B", {"needs": ["upi_pos", "cctv"]}), row("C", {"has_gstin": True, "needs": ["cctv"]}),
            row("D", {"needs": ["website"]})]
    m = score(cases, pred, ref)
    h = m["hallucination"]
    # has_gstin: gold null in A, B, D; predicted only in A, and that came from the deterministic pass
    assert h["has_gstin"] == {"n": 3, "rate": round(1 / 3, 4), "model_added": 0.0, "count": 1, "added_count": 0}
    assert h["has_udyam"]["n"] == 4 and h["has_udyam"]["rate"] == 0.25 and h["has_udyam"]["model_added"] == 0.25
    # needs: gold [] in A, B, D; B and D predict needs; B's upi_pos was deterministic but cctv is model-added
    assert h["needs"]["n"] == 3 and h["needs"]["rate"] == round(2 / 3, 4)
    assert h["needs"]["added_count"] == 2 and h["needs"]["model_added"] == round(2 / 3, 4)
    none = score(cases, ref, ref)["hallucination"]
    assert none["needs"]["model_added"] == 0.0 and none["has_udyam"]["model_added"] == 0.0


def test_chatter_rejection():
    cases = [case("A", category="abstain_chatter", text="can you hear me"),
             case("B", category="abstain_chatter", text="my voice is coming?"), case("C", city="Pune")]
    rows = [row("A", {}), row("B", {"business_type": "voice is coming"}), row("C", {"city": "Pune"})]
    m = score(cases, rows)
    assert m["chatter_rejection"] == {"n": 2, "rejected": 1, "rate": 0.5}
    assert ev.is_empty({"needs": [], "city": None}) and not ev.is_empty({"needs": ["cctv"]})


# --- bundle parity (real recommender) ------------------------------------------------------------------
def test_bundle_parity_with_real_recommend():
    pharmacy = dict(business_type="Pharmacy", canonical="Pharmacy", segment="micro", city="Chennai",
                    employee_count=3, needs=["cctv", "upi_pos"])
    office = dict(business_type="Law office", canonical="Law office", segment="prof", city="Pune", employee_count=12)
    expect = {"segment": "micro", "must_include": ["P01", "P23", "P19"], "must_exclude": ["P05"], "must_block": []}
    cases = [case("A", bundle=expect, **pharmacy), case("B", **office), case("C", **office)]
    rows = [row("A", {"business_type": "Chemist shop", "city": "Chennai", "employee_count": 3,
                      "needs": ["cctv", "upi_pos"]}),
            row("B", {"business_type": "Law firm", "city": "Pune", "employee_count": 12}),
            row("C", {"city": "Pune", "employee_count": 12})]  # business missed -> micro bundle
    m = score(cases, rows)
    assert m["bundle"]["parity"] == round(2 / 3, 4) and m["bundle"]["n"] == 3
    assert m["bundle"]["expect_rate"] == 1.0 and m["bundle"]["n_expect"] == 1
    gold_sig = ev.bundle_signature(ev.gold_profile_slots(gold(**office)))
    assert gold_sig["segment"] == "prof"
    assert not ev.bundle_parity(ev.bundle_signature({"city": "Pune", "employee_count": 12}), gold_sig)
    sig = ev.bundle_signature(ev.gold_profile_slots(gold(**pharmacy)))
    assert ev.expect_holds(sig, expect)
    assert not ev.expect_holds(sig, {**expect, "must_block": ["P15"]})
    assert not ev.expect_holds(sig, {**expect, "segment": "prof"})


# --- harness end to end ----------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def fx():
    return ev.load_fixture()


def test_harness_none_on_a_slice(fx):
    cases = fx["cases"][:12]
    rep = ev.evaluate(fx, cases, ["none"], subset=True)
    none = rep["providers"]["none"]
    assert none["status"] == "ok" and none["cases"] == 12 and none["latency_ms"]["turn"]["n"] == 12
    assert none["latency_ms"]["provider"]["n"] == 0 and none["turns"]["provider_calls"] == 0
    assert 0.0 <= none["slot_micro_f1"] <= 1.0 and none["bundle"]["n"] == 12
    assert set(rep) >= {"schema_version", "generated_at", "fixture", "providers", "gates", "resources", "cases"}
    assert rep["fixture"]["cases"] == 12 and rep["fixture"]["total_cases"] == len(fx["cases"])
    assert len(rep["cases"]) == 12
    r0 = rep["cases"][0]
    assert {"id", "lang", "category", "tags", "text", "gold", "pred"} <= set(r0)
    assert {"slots", "ok"} <= set(r0["pred"]["none"]) and "bundle_parity" in r0["pred"]["none"]["ok"]
    assert rep["gates"]["none_no_regression"]["pass"] is None  # subset run
    assert rep["gates"]["local_nlu_oov_f1"]["pass"] is None  # local_nlu not requested
    assert ev.exit_code(rep, check=True) == 0
    json.dumps(rep, ensure_ascii=False)  # serialisable
    assert "Advisor NLU benchmark" in ev.format_summary(rep)


class FakeHosted(BaseProvider):
    """A hosted-style provider that invents a CCTV need for every message (and states nothing else)."""

    name, model = "gemini", "fake-1"

    def __init__(self, fail=False):
        super().__init__()
        self.fail, self.calls = fail, 0

    def _probe(self):
        return True

    def complete_json(self, system, messages, json_schema, timeout=None):
        self.calls += 1
        if self.fail:
            raise RuntimeError("network down")
        return {"business_type": None, "city": None, "employee_count": None, "num_sites": None, "has_gstin": None,
                "has_udyam": None, "monthly_budget_inr": None, "current_internet": None, "needs": ["cctv"]}


def _unstated(fx, n=6):
    from app.advisor import nlu

    return [c for c in fx["cases"] if c["category"] == "abstain_unstated" and not c["gold"]["needs"]
            and not nlu.small_talk(c["text"])][:n]


def test_fake_provider_unstated_need_counts_as_model_added(fx, tmp_path, monkeypatch):
    monkeypatch.delenv("UDYAM_ADVISOR_TRUST_NEEDS", raising=False)
    cases = _unstated(fx)
    fake = FakeHosted()
    cache = ev.LlmCache(tmp_path / "gemini.jsonl")
    rep = ev.evaluate(fx, cases, ["none", "gemini"], subset=True,
                      injected={"gemini": ev.TimedProvider(fake, cache)})
    g, n = rep["providers"]["gemini"], rep["providers"]["none"]
    assert g["status"] == "ok" and g["trust_needs"] is True and fake.calls > 0
    added = sum(1 for r in rep["cases"] if r["pred"]["gemini"].get("added_needs") == ["cctv"])
    assert added >= 1
    assert g["hallucination"]["needs"]["added_count"] == added
    assert g["hallucination"]["needs"]["model_added"] == round(added / g["hallucination"]["needs"]["n"], 4)
    assert n["hallucination"]["needs"]["model_added"] == 0.0
    assert g["latency_ms"]["provider"]["n"] == fake.calls and g["turns"]["llm_used"] == fake.calls
    assert cache.writes == fake.calls and (tmp_path / "gemini.jsonl").exists()

    # replay: a provider that would fail returns the recorded responses instead
    dead = FakeHosted(fail=True)
    replay = ev.LlmCache(tmp_path / "gemini.jsonl")
    rep2 = ev.evaluate(fx, cases, ["gemini"], subset=True, injected={"gemini": ev.TimedProvider(dead, replay)})
    assert dead.calls == 0 and replay.hits == fake.calls and replay.misses == 0
    assert rep2["providers"]["gemini"]["hallucination"]["needs"]["added_count"] == added
    assert rep2["providers"]["gemini"]["turns"]["cached_calls"] == fake.calls


def test_failing_provider_falls_back_to_deterministic(fx):
    cases = _unstated(fx, 4)
    rep = ev.evaluate(fx, cases, ["gemini"], subset=True, injected={"gemini": FakeHosted(fail=True)})
    g, n = rep["providers"]["gemini"], rep["providers"]["none"]
    assert g["turns"]["provider_errors"] == g["turns"]["provider_calls"] > 0
    assert g["slot_micro"] == n["slot_micro"] and g["hallucination"] == n["hallucination"]


def test_unavailable_providers_are_skipped_not_faked(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    prov, reason, _ = ev.build_provider("anthropic")
    assert prov is None and "ANTHROPIC_API_KEY" in reason
    prov, reason, _ = ev.build_provider("local_nlu", local_nlu_dir="/nonexistent/nlu_onnx")
    assert prov is None and reason
    assert ev.build_provider("none") == (None, None, {})


def test_cli_usage_errors_and_subset_run(tmp_path):
    assert ev.main(["--providers", "none,bogus"]) == 2
    assert ev.main(["--publish", "--limit", "3"]) == 2
    out = tmp_path / "r.json"
    assert ev.main(["--providers", "none", "--limit", "3", "--check", "--out", str(out)]) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["subset"] is True and len(rep["cases"]) == 3


# --- gates / --check -----------------------------------------------------------------------------------
def _pm(f1=0.7, oov=0.5, parity=0.7, per_lang=None, hall=(0.0, 0.0, 0.0), added=(0.0, 0.0, 0.0), chatter=1.0,
        p95=20.0):
    per_lang = per_lang or {"en": parity, "hi": parity}
    h = {f: {"n": 50, "rate": r, "model_added": a} for f, r, a in zip(("has_gstin", "has_udyam", "needs"), hall,
                                                                       added)}
    return {"status": "ok", "slot_micro_f1": f1, "oov": {"slot_micro_f1": oov}, "needs": {"micro": {"f1": f1}},
            "bundle": {"parity": parity, "expect_rate": 1.0}, "hallucination": h,
            "chatter_rejection": {"n": 20, "rejected": int(20 * chatter), "rate": chatter},
            "latency_ms": {"provider": {"p95": p95}},
            "by_base_lang": {k: {"bundle_parity": v} for k, v in per_lang.items()}}


def _report(none, local=None, sha="abc", artifact=120.0):
    provs = {"none": none}
    if local is not None:
        provs["local_nlu"] = local
    return {"fixture": {"sha256": sha}, "providers": provs, "resources": {"artifact_mb": artifact}}


def _gates(rep, snapshot=None, subset=False):
    rep["gates"] = ev.compute_gates(rep, snapshot, subset)
    return rep["gates"]


def test_gates_none_regression_vs_snapshot():
    snap = {"fixture": {"sha256": "abc"}, "providers": {"none": _pm(f1=0.8)}, "generated_at": "t"}
    rep = _report(_pm(f1=0.7))
    g = _gates(rep, snap)
    assert g["none_no_regression"]["pass"] is False and "slot_micro_f1" in g["none_no_regression"]["detail"]
    assert ev.exit_code(rep, check=True) == 1 and ev.exit_code(rep, check=False) == 0
    assert _gates(_report(_pm(f1=0.8)), snap)["none_no_regression"]["pass"] is True
    worse_hall = _report(_pm(f1=0.8, hall=(0.05, 0.0, 0.0)))
    assert _gates(worse_hall, snap)["none_no_regression"]["pass"] is False
    assert _gates(_report(_pm(f1=0.7), sha="other"), snap)["none_no_regression"]["pass"] is False  # stale snapshot
    assert _gates(_report(_pm(f1=0.7)), snap, subset=True)["none_no_regression"]["pass"] is None
    nosnap = _report(_pm())
    assert _gates(nosnap, None)["none_no_regression"]["pass"] is None and ev.exit_code(nosnap, True) == 0


def test_gates_local_nlu_pass_and_each_failure():
    none = _pm(oov=0.5, parity=0.7, hall=(0.02, 0.0, 0.03))
    good = _pm(oov=0.8, parity=0.85, hall=(0.02, 0.0, 0.03), added=(0.0, 0.0, 0.01), p95=40.0)
    rep = _report(none, good)
    g = _gates(rep)
    assert all(g[k]["pass"] is True for k in g if k.startswith("local_nlu")), g
    assert ev.exit_code(rep, check=True) == 0
    bad = {
        "local_nlu_oov_f1": dict(oov=0.5),
        "local_nlu_bundle_parity": dict(parity=0.7, per_lang={"en": 0.7, "hi": 0.7}),
        "local_nlu_bundle_parity_per_lang": dict(per_lang={"en": 0.95, "hi": 0.6}),
        "local_nlu_model_added": dict(added=(0.0, 0.02, 0.0)),
        "local_nlu_hallucination": dict(hall=(0.02, 0.0, 0.05)),
        "local_nlu_chatter_rejection": dict(chatter=0.95),
        "local_nlu_provider_p95": dict(p95=250.0),
    }
    for gate, kw in bad.items():
        params = dict(oov=0.8, parity=0.85, hall=(0.02, 0.0, 0.03), p95=40.0)
        params.update(kw)
        r = _report(none, _pm(**params))
        gg = _gates(r)
        assert gg[gate]["pass"] is False, (gate, gg[gate])
        assert ev.exit_code(r, check=True) == 1
    big = _report(none, good, artifact=400.0)
    assert _gates(big)["local_nlu_artifact_size"]["pass"] is False
    skipped = _report(none, {"status": "skipped", "skip_reason": "no model"})
    gs = _gates(skipped)
    assert all(gs[k]["pass"] is None for k in gs if k.startswith("local_nlu"))
    assert ev.exit_code(skipped, check=True) == 0


# --- API -------------------------------------------------------------------------------------------------
def _write(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report), encoding="utf-8")


def test_benchmark_route_sources(client, tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "var_dir", tmp_path / "var")
    monkeypatch.setattr(s, "data_dir", tmp_path / "data")
    r = client.get(f"{API}/benchmark")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is False and "provider" in body["active"]

    snap = {"schema_version": 1, "providers": {"none": {"status": "ok"}}, "cases": [{"id": "E001"}], "tag": "snap"}
    _write(tmp_path / "data" / "ground_truth" / "advisor_eval.json", snap)
    body = client.get(f"{API}/benchmark").json()
    assert body["available"] is True and body["source"] == "data/ground_truth/advisor_eval.json"
    assert body["tag"] == "snap" and "cases" not in body and "provider" in body["active"]
    body = client.get(f"{API}/benchmark", params={"detail": "cases"}).json()
    assert body["cases"] == [{"id": "E001"}] and body["detail"] == "cases"

    var_path = tmp_path / "var" / "ml" / "advisor_eval.json"
    _write(var_path, {**snap, "tag": "var"})
    body = client.get(f"{API}/benchmark").json()
    assert body["source"] == "var/ml/advisor_eval.json" and body["tag"] == "var" and "cases" not in body

    var_path.write_text("{not json", encoding="utf-8")  # a broken local run falls back to the snapshot
    body = client.get(f"{API}/benchmark", params={"detail": "bogus"}).json()
    assert body["tag"] == "snap" and body["detail"] == "summary" and "cases" not in body


def test_business_match_knows_the_non_dataset_canonical_types():
    # classify_detail maps "Restaurant" / "Gym" / "IT services office" to a segment only; they are canonical too.
    from scripts.eval_advisor_nlu import business_matches, canonical_business

    for name in ("Restaurant", "Gym", "IT services office"):
        gold = {"business_type": name, "canonical": name, "segment": None}
        assert canonical_business(name) == name and business_matches(gold, name)
        assert business_matches(gold, name.lower())
    assert canonical_business("chemist shop") == "Pharmacy"
    assert not business_matches({"business_type": "Gym", "canonical": "Gym", "segment": "micro"}, "Salon")


def test_stale_snapshot_fails_check_but_not_a_republish():
    # Review finding: a fixture edit used to switch the CI regression guard off silently (pass=None).
    snap = {"fixture": {"sha256": "old"}, "providers": {"none": _pm(f1=0.8)}, "generated_at": "t"}
    g = ev.compute_gates(_report(_pm(f1=0.9), sha="new"), snap, False)
    assert g["none_no_regression"]["pass"] is False and "stale" in g["none_no_regression"]["detail"]
    g = ev.compute_gates(_report(_pm(f1=0.9), sha="new"), snap, False, stale_snapshot_fails=False)
    assert g["none_no_regression"]["pass"] is None


def test_publish_refuses_to_overwrite_the_baseline_when_gates_fail(tmp_path, monkeypatch):
    snap = tmp_path / "snap.json"
    monkeypatch.setattr(ev, "snapshot_path", lambda: snap)
    failing = {"fixture": {"sha256": "x"}, "providers": {}, "gates": {"g": {"pass": False, "detail": "d"}},
               "resources": {}, "cases": []}
    monkeypatch.setattr(ev, "evaluate", lambda *a, **k: failing)
    monkeypatch.setattr(ev, "format_summary", lambda r: "")
    out = tmp_path / "out.json"
    assert ev.main(["--providers", "none", "--publish", "--out", str(out)]) == 1 and not snap.exists()
    assert ev.main(["--providers", "none", "--publish", "--force-publish", "--out", str(out)]) == 0 and snap.exists()


def test_city_added_precision_gate():
    # An unknown town mapped to a similar-sounding catalogue city changes tier/state: model-filled cities must be
    # right at least 9 times in 10.
    good = _pm(f1=0.8, oov=0.6, parity=0.8)
    good["city_added"] = {"n": 10, "right": 9, "wrong": 1, "precision": 0.9}
    assert _gates(_report(_pm(), good))["local_nlu_city_added_precision"]["pass"] is True
    bad = _pm(f1=0.8, oov=0.6, parity=0.8)
    bad["city_added"] = {"n": 24, "right": 11, "wrong": 13, "precision": 0.4583}
    g = _gates(_report(_pm(), bad))["local_nlu_city_added_precision"]
    assert g["pass"] is False and "13 wrong" in g["detail"]
