"""On-host NLU provider (advisor/llm/local_nlu.py) against the hand-wired tiny model in tests/fixtures/nlu_tiny/
(built by scripts/make_tiny_nlu_model.py: chosen words fire chosen heads, everything else abstains)."""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

import pytest

from app.advisor import dialog, nlu, nlu_labels
from app.advisor.llm import get_provider, reset_provider
from app.advisor.llm.base import LLMError
from app.advisor.llm.local_nlu import LocalNluProvider
from app.core.config import get_settings
from app.schemas.common import BusinessProfile

TINY = Path(__file__).parent / "fixtures" / "nlu_tiny"
SCHEMA = nlu.LLM_EXTRACT_SCHEMA


def _user(text: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": text}]


def _check_schema(out: dict) -> None:
    """Minimal validator for nlu.LLM_EXTRACT_SCHEMA (types incl. the needs enum, no extra keys)."""
    props = SCHEMA["properties"]
    assert set(out) == set(SCHEMA["required"]) == set(props)
    py = {"string": str, "integer": int, "boolean": bool, "null": type(None), "array": list}
    for k, spec in props.items():
        types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
        v = out[k]
        assert any(isinstance(v, py[t]) and not (t == "integer" and isinstance(v, bool)) for t in types), (k, v)
        if spec["type"] == "array":
            assert all(isinstance(x, str) and x in spec["items"]["enum"] for x in v), v
            assert len(v) == len(set(v))


@pytest.fixture
def tiny() -> LocalNluProvider:
    return LocalNluProvider(TINY)


@pytest.fixture
def settings_local(monkeypatch):
    """llm_provider=local_nlu pointing at a given dir; the provider cache is reset before and after."""
    s = get_settings()

    def use(model_dir: Path):
        monkeypatch.setattr(s, "llm_provider", "local_nlu")
        monkeypatch.setattr(s, "local_nlu_dir", model_dir)
        reset_provider()
        return s

    yield use
    monkeypatch.undo()
    reset_provider()


# -- missing / broken model ----------------------------------------------------------------------
def test_missing_dir_is_unavailable_with_a_clear_reason(tmp_path):
    p = LocalNluProvider(tmp_path / "nope")
    st = p.status()
    assert st["provider"] == "local_nlu" and st["available"] is False and st["loaded"] is False
    assert st["last_error"] == f"model not found: {tmp_path / 'nope'}"
    assert st["trust_needs"] is False and not p.trusts_needs()
    with pytest.raises(LLMError, match="model not found"):
        p.complete_json("s", _user("i run a garage"), SCHEMA)
    assert p.status()["available"] is False


def test_missing_file_is_named(tmp_path):
    d = tmp_path / "m"
    shutil.copytree(TINY, d)
    (d / "tokenizer.json").unlink()
    st = LocalNluProvider(d).status()
    assert st["available"] is False and "tokenizer.json" in st["last_error"]


def test_label_hash_mismatch_is_unavailable(tmp_path):
    d = tmp_path / "m"
    shutil.copytree(TINY, d)
    card = json.loads((d / "nlu_model_card.json").read_text())
    card["labels"]["city"] = card["labels"]["city"][1:]  # other labels, same old hash
    (d / "nlu_model_card.json").write_text(json.dumps(card))
    p = LocalNluProvider(d)
    assert p.status()["available"] is False and "label_spec_hash" in p.last_error
    with pytest.raises(LLMError):
        p.predict("garage")


def test_unknown_labels_are_rejected_even_with_a_matching_hash(tmp_path):
    d = tmp_path / "m"
    shutil.copytree(TINY, d)
    card = json.loads((d / "nlu_model_card.json").read_text())
    card["labels"]["needs"] = [*card["labels"]["needs"], "teleport"]
    card["label_spec_hash"] = nlu_labels.label_spec_hash(card["labels"])
    (d / "nlu_model_card.json").write_text(json.dumps(card))
    p = LocalNluProvider(d)
    assert not p.available() and "NEED_TAGS" in p.last_error


def test_a_broken_model_file_fails_the_load_once_and_marks_unavailable(tmp_path):
    d = tmp_path / "m"
    shutil.copytree(TINY, d)
    (d / "model.onnx").write_bytes(b"not an onnx graph")
    p = LocalNluProvider(d)
    assert p.available()  # the probe never loads the model
    with pytest.raises(LLMError, match="load failed"):
        p.complete_json("s", _user("garage"), SCHEMA)
    st = p.status()
    assert st["available"] is False and st["loaded"] is False and st["last_error"].startswith("load failed")


def test_registry_with_a_missing_dir_behaves_like_provider_none(settings_local, tmp_path):
    settings_local(tmp_path / "absent")
    p = get_provider()
    assert isinstance(p, LocalNluProvider) and p.status()["available"] is False
    text = "hum tent house chalate hain, gst registered hai"
    assert dialog.extract_slots(text, ["business_type"], p) == (nlu.merge(nlu.extract(text, ["business_type"]),
                                                                          None, text=text, trust_llm_needs=False),
                                                                False)
    d = dialog.Dialog(state="GREETING", profile=BusinessProfile(), meta={}, language="en", provider=p)
    d.start()
    r = d.handle("i run a garage near the bus stand")
    assert r.llm_used is False


# -- the tiny model ----------------------------------------------------------------------------------
def test_complete_json_returns_exactly_the_schema_keys(tiny):
    for text in ("i have a chemist shop in lucknow, need cctv", "hello how are you", "gst hai yes", "", "tent"):
        out = tiny.complete_json("ignored", _user(text), SCHEMA)
        _check_schema(out)
        assert out["employee_count"] is None and out["num_sites"] is None
        assert out["monthly_budget_inr"] is None and out["current_internet"] is None
    out = tiny.complete_json("s", _user("i have a chemist shop in lucknow, need cctv"), SCHEMA)
    # city fills are opt-in (settings.local_nlu_city): the model still predicts it (see predict), but does not fill it
    assert out["business_type"] == "Pharmacy" and out["city"] is None and out["needs"] == ["cctv"]
    assert tiny.predict("i have a chemist shop in lucknow")["city"] == "Lucknow"


def test_city_fill_is_opt_in(monkeypatch):
    monkeypatch.setattr(get_settings(), "local_nlu_city", True)
    p = LocalNluProvider(TINY)
    assert p.fill_city and p.status()["fill_city"] is True
    assert p.complete_json("s", _user("i have a chemist shop in lucknow"), SCHEMA)["city"] == "Lucknow"


def test_last_user_message_is_the_one_read(tiny):
    msgs = [{"role": "user", "content": "garage"}, {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "hello"}]
    assert tiny.complete_json("s", msgs, SCHEMA)["business_type"] is None
    with pytest.raises(LLMError, match="no user message"):
        tiny.complete_json("s", [{"role": "assistant", "content": "garage"}], SCHEMA)


def test_below_threshold_text_abstains(tiny):
    for text in ("hello how are you", "good morning", "can you hear me", "yes", "gst", "what is this"):
        out = tiny.complete_json("s", _user(text), SCHEMA)
        assert out == {**dict.fromkeys(SCHEMA["required"]), "needs": []}, text


def test_registration_needs_the_key_word_and_a_status(tiny):
    assert tiny.predict("gst hai yes")["has_gstin"] is True
    assert tiny.predict("gst nahi hai")["has_gstin"] is False
    assert tiny.predict("udyam haan")["has_udyam"] is True
    assert tiny.predict("gst")["has_gstin"] is None


def test_oov_business_keeps_the_owner_phrase_in_the_right_segment(tiny):
    r = tiny.predict("mera tent house hai")  # leading possessive + trailing copula stripped, capitalised
    assert r["business_type"] == "Tent house" and r["bt_label"] == "other:micro" and r["segment"] == "micro"
    r = tiny.predict("detective agency")
    assert r["business_type"] == "Detective agency" and r["segment"] == "prof"
    # the phrase classifies as micro, not mfg -> the generic manufacturing label
    assert tiny.predict("brick kiln")["business_type"] == nlu_labels.GENERIC_BUSINESS["mfg"]
    # a sentence that also names a need is not a business name -> generic label of the segment
    r = tiny.predict("garage mein cctv chahiye")
    assert r["business_type"] == nlu_labels.GENERIC_BUSINESS["micro"] and r["needs"] == ["cctv"]


def test_clean_phrase_rules():
    c = LocalNluProvider.clean_phrase
    assert c("car garage hai") == "Car garage"
    assert c("tent house chhe") == "Tent house"
    assert c("hai") == "Hai"  # never strips a phrase down to nothing
    assert c("my brick kiln in lucknow") is None  # names a city
    assert c("this is a very long sentence about many many things") is None


def test_predict_exposes_scores(tiny):
    r = tiny.predict("i have a chemist shop in lucknow")
    sc = r["scores"]
    assert set(sc) == {"needs", "biz", "bt", "gst", "udyam", "city"}
    assert set(sc["needs"]) == set(nlu_labels.NEED_LABELS) and sc["bt"]["label"] == "Pharmacy"
    assert sc["biz"] > 0.5 and sc["city"] == {"label": "Lucknow", "p": sc["city"]["p"]} and sc["city"]["p"] > 0.5
    assert abs(sum(sc["gst"].values()) - 1) < 1e-3


def test_complete_text_is_disabled(tiny):
    with pytest.raises(LLMError) as ei:
        tiny.complete_text("s", _user("write me a poem"))
    assert str(ei.value) == "NLG disabled for encoder provider"


def test_status_fields(tiny):
    st = tiny.status()
    assert st == {"provider": "local_nlu", "model": "udyam-nlu-tiny-test:test", "available": True,
                  "last_latency_ms": None, "last_error": None, "model_dir": str(TINY), "loaded": False,
                  "trust_needs": True, "threads": 1, "fill_city": False}
    tiny.complete_json("s", _user("garage"), SCHEMA)
    st = tiny.status()
    assert st["loaded"] is True and isinstance(st["last_latency_ms"], int) and st["last_error"] is None
    assert tiny.trusts_needs() and tiny.load_count == 1


def test_threads_follow_settings(monkeypatch):
    monkeypatch.setattr(get_settings(), "local_nlu_threads", 2)
    assert LocalNluProvider(TINY).threads == 2


def test_cold_start_is_thread_safe(tiny, monkeypatch):
    import onnxruntime as ort

    sessions = []
    real = ort.InferenceSession

    def counting(*a, **k):
        sessions.append(1)
        return real(*a, **k)

    monkeypatch.setattr(ort, "InferenceSession", counting)
    texts = ["i have a chemist shop in lucknow", "garage mein cctv chahiye", "hello", "gst hai yes", "tent house"]
    expected = {t: LocalNluProvider(TINY).complete_json("s", _user(t), SCHEMA) for t in texts}
    sessions.clear()
    barrier = threading.Barrier(8)
    results, errors = [], []

    def worker(i: int) -> None:
        try:
            barrier.wait()
            for j in range(25):
                t = texts[(i + j) % len(texts)]
                results.append((t, tiny.complete_json("s", _user(t), SCHEMA)))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(30)
    assert not errors and len(results) == 200
    assert len(sessions) == 1 and tiny.load_count == 1
    assert all(out == expected[t] for t, out in results)


def test_warmup_loads(tiny):
    tiny.warmup()
    assert tiny.loaded and tiny.load_count == 1


# -- integration ------------------------------------------------------------------------------------
def test_dialog_fills_an_oov_business_and_a_need(tiny):
    d = dialog.Dialog(state="GREETING", profile=BusinessProfile(), meta={}, language="en", provider=tiny)
    d.start()
    r = d.handle("mera tent house hai")
    assert r.llm_used and d.profile.business_type == "Tent house"
    slots, used = dialog.extract_slots("we want wifi for customers", [], tiny)
    assert used and "wifi_guest" in slots["needs"]  # tiny card: trust_needs true


def test_merge_still_drops_gst_without_evidence(tiny):
    # (expecting [] so the deterministic bare "hai" = yes answer does not fill has_gstin first)
    assert tiny.predict("we are registered")["has_gstin"] is True  # the model says yes ...
    assert nlu.extract("we are registered", []) == {}
    slots, used = dialog.extract_slots("we are registered", [], tiny)
    assert used and "has_gstin" not in slots  # ... but the text never mentions GST
    slots, _ = dialog.extract_slots("gst hai yes", ["monthly_budget_inr", "has_gstin"], tiny)
    assert slots["has_gstin"] is True


def test_health_reports_the_provider(client, settings_local):
    settings_local(TINY)
    llm = client.get("/api/v1/health").json()["llm"]
    assert llm["provider"] == "local_nlu" and llm["available"] is True
    assert llm["model"] == "udyam-nlu-tiny-test:test" and llm["loaded"] is False


def test_startup_hook_warms_only_local_nlu(settings_local, monkeypatch):
    from app.advisor import startup

    monkeypatch.setattr(get_settings(), "llm_provider", "none")
    started = []
    monkeypatch.setattr(startup.threading, "Thread", lambda *a, **k: started.append(1))
    assert startup.on_startup() is None and not started
    monkeypatch.undo()

    settings_local(TINY)
    t = startup.on_startup()
    assert isinstance(t, threading.Thread) and t.daemon
    t.join(30)
    p = get_provider()
    assert isinstance(p, LocalNluProvider) and p.loaded and p.load_count == 1


# --- review findings ---------------------------------------------------------------------
def _copy_tiny(tmp_path, mutate=None):
    import json as _json
    import shutil

    d = tmp_path / "m"
    shutil.copytree(TINY, d)
    if mutate:
        from app.advisor import nlu_labels

        card = _json.loads((d / "nlu_model_card.json").read_text(encoding="utf-8"))
        mutate(card["labels"])
        card["label_spec_hash"] = nlu_labels.label_spec_hash(card["labels"])
        (d / "nlu_model_card.json").write_text(_json.dumps(card), encoding="utf-8")
    return d


def test_card_with_off_spec_segments_or_cities_is_unavailable(tmp_path):
    from app.advisor.llm.local_nlu import LocalNluProvider

    bad_seg = _copy_tiny(tmp_path / "a", lambda lab: lab["segment_of"].update({"Pharmacy": "retail"}))
    p = LocalNluProvider(bad_seg)
    assert not p.available() and "segment" in p.last_error
    bad_city = _copy_tiny(tmp_path / "b", lambda lab: lab["city"].__setitem__(0, "Atlantis"))
    p = LocalNluProvider(bad_city)
    assert not p.available() and "city" in p.last_error


def test_transient_load_failure_is_retried(tmp_path, monkeypatch):
    from app.advisor.llm import local_nlu
    from app.advisor.llm.base import LLMError

    p = local_nlu.LocalNluProvider(_copy_tiny(tmp_path))
    real = p._load
    monkeypatch.setattr(p, "_load", lambda card: (_ for _ in ()).throw(MemoryError("tight")))
    with pytest.raises(LLMError):
        p.predict("chemist")
    assert p._load_error is None and not p.available()  # resting, not dead
    monkeypatch.setattr(p, "_load", real)
    p._retry_at = 0.0
    p._avail = None
    assert p.available() and p.predict("chemist")["business_type"] == "Pharmacy"


def test_permanent_load_failure_stays_failed(tmp_path, monkeypatch):
    from app.advisor.llm import local_nlu
    from app.advisor.llm.base import LLMError

    p = local_nlu.LocalNluProvider(_copy_tiny(tmp_path))
    monkeypatch.setattr(p, "_load", lambda card: (_ for _ in ()).throw(RuntimeError("bad protobuf")))
    with pytest.raises(LLMError):
        p.predict("chemist")
    assert p._load_error and not p.available()
