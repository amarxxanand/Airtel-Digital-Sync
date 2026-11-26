"""Dry-run dataset conversion of scripts/finetune_qwen_lora.py (no torch, no GPU, no download)."""

from __future__ import annotations

import json
import sys

import pytest

from app.advisor import nlu, nlu_labels as L
from scripts import finetune_qwen_lora as Q


def _row(i, text, business=None, city=None, gst=None, udyam=None, needs=()):
    return {"id": f"en-{i:06d}", "lang": "en", "family": f"en/f/{i}", "split": "train", "source": "frame",
            "text": text, "labels": {"business": business, "city": city, "has_gstin": gst, "has_udyam": udyam,
                                     "needs": list(needs)}}


def _write(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


@pytest.fixture
def tiny(tmp_path):
    tag_a, tag_b = L.NEED_LABELS[5], L.NEED_LABELS[1]
    rows = [
        _row(1, "I run a pharmacy in Lucknow, no GST yet", "Pharmacy", "Lucknow", False, None, [tag_a, tag_b, tag_a]),
        _row(2, "we make pickles at home", "other:mfg"),
        _row(3, "small garage near the station", "other:micro", None, None, True),
        _row(4, "is my voice coming?"),
        _row(5, "good morning", None, None, None, None, []),
    ]
    ds = tmp_path / "ds"
    ds.mkdir()
    _write(ds / "train.jsonl", rows)
    _write(ds / "val.jsonl", rows[:2])
    return ds, rows, tmp_path / "out"


def test_label_mapping_and_schema(tiny):
    _, rows, _ = tiny
    ex = [Q.build_example(r) for r in rows]
    objs = [json.loads(e["completion"][0]["content"]) for e in ex]
    for o in objs:
        assert tuple(o) == Q.SCHEMA_KEYS and set(o) == set(nlu.LLM_EXTRACT_SCHEMA["properties"])
        assert o["employee_count"] is None and o["num_sites"] is None
        assert o["monthly_budget_inr"] is None and o["current_internet"] is None
    assert objs[0]["business_type"] == "Pharmacy" and objs[0]["city"] == "Lucknow"
    assert objs[0]["has_gstin"] is False and objs[0]["has_udyam"] is None
    assert objs[0]["needs"] == [t for t in L.NEED_LABELS if t in {L.NEED_LABELS[5], L.NEED_LABELS[1]}]
    assert ex[0]["prompt"][0] == {"role": "system", "content": nlu.LLM_EXTRACT_SYSTEM}
    assert ex[0]["prompt"][1] == {"role": "user", "content": rows[0]["text"]}
    assert ex[0]["completion"][0]["role"] == "assistant"
    # compact JSON, non-ASCII untouched
    assert ", " not in ex[0]["completion"][0]["content"] and ": " not in ex[0]["completion"][0]["content"]


def test_other_segment_maps_to_generic_name(tiny):
    _, rows, _ = tiny
    assert json.loads(Q.build_example(rows[1])["completion"][0]["content"])["business_type"] == \
        L.GENERIC_BUSINESS["mfg"]
    o = json.loads(Q.build_example(rows[2])["completion"][0]["content"])
    assert o["business_type"] == L.GENERIC_BUSINESS["micro"] and o["has_udyam"] is True
    for seg, name in L.GENERIC_BUSINESS.items():
        assert Q.business_name(f"other:{seg}") == name


def test_abstention_is_all_null(tiny):
    _, rows, _ = tiny
    for r in rows[3:]:
        e = Q.build_example(r)
        o = json.loads(e["completion"][0]["content"])
        assert e["abstain"] is True
        assert all(v is None for k, v in o.items() if k != "needs") and o["needs"] == []
        assert nlu.sanitize_llm(o) == {}


def test_validator_rejects_bad_targets():
    good = Q.target_dict({"business": "Pharmacy", "city": "Lucknow", "has_gstin": None, "has_udyam": None,
                          "needs": []})
    assert Q.validate_target(Q.compact_json(good), good) == []
    assert Q.validate_target("not json", good)
    assert Q.validate_target(Q.compact_json({**good, "has_gstin": "yes"}), good)
    assert Q.validate_target(Q.compact_json({k: v for k, v in good.items() if k != "city"}), good)
    with pytest.raises(ValueError):
        Q.business_name("Spaceship dealer")
    with pytest.raises(ValueError):
        Q.target_dict({"business": None, "city": "Atlantis", "has_gstin": None, "has_udyam": None, "needs": []})
    with pytest.raises(ValueError):
        Q.target_dict({"business": None, "city": None, "has_gstin": None, "has_udyam": None, "needs": ["bogus"]})


def test_dry_run_cli_writes_files_and_imports_no_torch(tiny, capsys):
    ds, rows, out = tiny
    before = {m for m in ("torch", "transformers", "peft", "trl", "bitsandbytes") if m in sys.modules}
    assert Q.main(["--dry-run", "--dataset-dir", str(ds), "--out", str(out)]) == 0
    after = {m for m in ("torch", "transformers", "peft", "trl", "bitsandbytes") if m in sys.modules}
    assert after == before
    lines = (out / "sft_train.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(rows) and len((out / "sft_val.jsonl").read_text().splitlines()) == 2
    text = capsys.readouterr().out
    assert "train: 5 examples, 2 abstain" in text and text.count("--- sample") == 3 and "dry run" in text


def test_modelfile_and_defaults():
    mf = Q.modelfile_text("x.gguf")
    assert mf.startswith("FROM ./x.gguf") and "<|im_start|>assistant" in mf and "{{ .Content }}" in mf
    assert Q.DEFAULTS["lora_r"] == 16 and Q.DEFAULTS["lora_alpha"] == 32 and Q.DEFAULTS["grad_accum"] == 16
    assert Q.DEFAULTS["max_length"] == 384 and Q.DEFAULTS["batch_size"] == 1
    assert Q.LORA_TARGETS == ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
