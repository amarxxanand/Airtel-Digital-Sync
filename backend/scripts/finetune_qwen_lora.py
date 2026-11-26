"""Optional bonus track: QLoRA fine-tune of Qwen2.5-3B-Instruct on the advisor NLU dataset, exported to GGUF.

This is the offline GPU counterpart of the CPU ONNX track (scripts/train_advisor_nlu.py). It teaches a small
generative model the exact job ``nlu.LLM_EXTRACT_SYSTEM`` / ``nlu.LLM_EXTRACT_SCHEMA`` give to hosted LLMs, using
the same synthetic dataset (var/ml/nlu_dataset/{train,val}.jsonl), so the Ollama provider can be benchmarked
against ``local_nlu`` on the same eval fixture. It is NOT shipped to production (a 3B model does not fit the
t3.small budget); it exists to answer "does a fine-tuned 3B LLM beat the 118M encoder?".

STATUS: the GPU path (stages ``train``, ``merge``, ``gguf``) is UNTESTED in this repository. Real training takes
hours on the shared RTX 3060 6 GB and was deliberately not run. Only ``--dry-run`` (dataset conversion and
validation, no torch import, no download) is exercised, by tests/test_finetune_qwen_lora.py.

Stages (``--stages``, comma separated, default ``dataset,train,merge``):

  dataset  build chat SFT examples from train/val jsonl -> var/ml/qlora/sft_{train,val}.jsonl. Every assistant
           message is compact JSON with all 9 schema keys, and is checked to parse, match the schema and survive
           ``nlu.sanitize_llm`` unchanged. No GPU packages needed.
  train    QLoRA: peft LoRA (r16, alpha32, dropout 0.05, all linear projections) on a 4-bit nf4 double-quant base
           with bf16 compute; trl SFTTrainer, loss on the assistant message only, gradient checkpointing, paged
           8-bit AdamW, batch 1 x grad-accum 16, max length 384, 1 epoch. -> var/ml/qlora/adapter/
  merge    merge the adapter into a bf16 copy of the base model -> var/ml/qlora/merged/ (HF safetensors)
  gguf     (optional, needs ``--llama-cpp /path/to/llama.cpp``) convert_hf_to_gguf.py + llama-quantize Q4_K_M, and
           write var/ml/qlora/ollama/Modelfile. Then:
               cd var/ml/qlora/ollama && ollama create udyam-nlu-qwen -f Modelfile
               UDYAM_OLLAMA_MODEL=udyam-nlu-qwen .venv/bin/python scripts/eval_advisor_nlu.py --providers none,ollama

Usage::

    .venv/bin/python scripts/finetune_qwen_lora.py --dry-run                  # validate data, no torch
    .venv-train/bin/python scripts/finetune_qwen_lora.py --stages dataset,train,merge
    .venv-train/bin/python scripts/finetune_qwen_lora.py --stages gguf --llama-cpp ~/src/llama.cpp

Extra packages (peft, trl, bitsandbytes, accelerate, datasets) are listed in requirements-train.txt. Free the GPU
(stop Ollama models, no parallel jobs) before ``train``. Merging needs ~7 GB of host RAM for the bf16 3B model.

DPDP: training text is the synthetic template dataset only (no KYC document, registry row, lead or other
personal data). Module-level imports are stdlib + app modules; torch / transformers / peft / trl / bitsandbytes
are imported inside the functions that need them.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.advisor import nlu, nlu_labels as L  # noqa: E402

DATASET_DIR = BACKEND / "var" / "ml" / "nlu_dataset"
OUT_DIR = BACKEND / "var" / "ml" / "qlora"

BASE_MODEL = "Qwen/Qwen2.5-3B-Instruct"
OLLAMA_NAME = "udyam-nlu-qwen"
SCHEMA_KEYS: tuple[str, ...] = tuple(nlu.LLM_EXTRACT_SCHEMA["required"])
LORA_TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]

DEFAULTS: dict[str, Any] = {
    "lora_r": 16, "lora_alpha": 32, "lora_dropout": 0.05,
    "batch_size": 1, "grad_accum": 16, "max_length": 384, "epochs": 1.0, "lr": 2e-4, "seed": 42,
    "warmup_ratio": 0.03, "optim": "paged_adamw_8bit",
}


# ---------------------------------------------------------------------------------------------------------------
# Dataset conversion (pure, no GPU packages)
# ---------------------------------------------------------------------------------------------------------------
def business_name(label: str | None) -> str | None:
    """Dataset business label -> the English name the extraction prompt asks for."""
    if label is None:
        return None
    if label.startswith("other:"):
        seg = label.split(":", 1)[1]
        if seg not in L.GENERIC_BUSINESS:
            raise ValueError(f"unknown segment in business label {label!r}")
        return L.GENERIC_BUSINESS[seg]
    if label not in L.BT_CANONICAL:
        raise ValueError(f"unknown business label {label!r}")
    return label


def target_dict(labels: dict[str, Any]) -> dict[str, Any]:
    """Dataset ``labels`` -> the 9-key extraction object the model must emit (numbers and current_internet null)."""
    city = labels.get("city")
    if city is not None and city not in L.CITY_KNOWN:
        raise ValueError(f"unknown city label {city!r}")
    for k in ("has_gstin", "has_udyam"):
        if labels.get(k) not in (None, True, False):
            raise ValueError(f"{k} must be true/false/null, got {labels.get(k)!r}")
    needs = labels.get("needs") or []
    bad = [n for n in needs if n not in L.NEED_LABELS]
    if bad:
        raise ValueError(f"unknown need tags {bad}")
    wanted = set(needs)
    return {
        "business_type": business_name(labels.get("business")),
        "city": city,
        "employee_count": None,
        "num_sites": None,
        "has_gstin": labels.get("has_gstin"),
        "has_udyam": labels.get("has_udyam"),
        "monthly_budget_inr": None,
        "current_internet": None,
        "needs": [t for t in L.NEED_LABELS if t in wanted],  # canonical order, deduplicated
    }


def compact_json(obj: dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _type_ok(spec: dict[str, Any], value: Any) -> bool:
    types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
    for t in types:
        if t == "null" and value is None:
            return True
        if t == "string" and isinstance(value, str):
            return True
        if t == "boolean" and isinstance(value, bool):
            return True
        if t == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if t == "array" and isinstance(value, list):
            enum = spec.get("items", {}).get("enum")
            return all(isinstance(v, str) and (enum is None or v in enum) for v in value)
    return False


def validate_target(text: str, expected: dict[str, Any]) -> list[str]:
    """Problems with an assistant message (empty = fine): parses, matches LLM_EXTRACT_SCHEMA, survives sanitize_llm."""
    try:
        obj = json.loads(text)
    except ValueError as exc:
        return [f"not JSON: {exc}"]
    if not isinstance(obj, dict):
        return ["not a JSON object"]
    problems: list[str] = []
    props = nlu.LLM_EXTRACT_SCHEMA["properties"]
    if set(obj) != set(props):
        problems.append(f"keys differ from schema: {sorted(set(obj) ^ set(props))}")
    for k, spec in props.items():
        if k in obj and not _type_ok(spec, obj[k]):
            problems.append(f"{k}: bad value {obj[k]!r}")
    if obj != expected:
        problems.append("assistant JSON differs from the label-derived target")
    if problems:
        return problems
    clean = nlu.sanitize_llm(obj)
    want: dict[str, Any] = {}
    if obj["business_type"] is not None:
        want["business_type"] = obj["business_type"]
    if obj["city"] is not None:
        want["city"] = obj["city"]
    for k in ("has_gstin", "has_udyam"):
        if obj[k] is not None:
            want[k] = obj[k]
    if obj["needs"]:
        want["needs"] = obj["needs"]
    got = {k: v for k, v in clean.items() if k not in ("state", "city_tier")}
    if got != want:
        problems.append(f"sanitize_llm changed the target: {got} != {want}")
    return problems


def build_example(row: dict[str, Any]) -> dict[str, Any]:
    """One dataset row -> prompt/completion chat example (loss is taken on the completion only)."""
    target = target_dict(row["labels"])
    answer = compact_json(target)
    problems = validate_target(answer, target)
    if problems:
        raise ValueError(f"{row.get('id')}: {'; '.join(problems)}")
    return {
        "id": row.get("id"), "lang": row.get("lang"), "abstain": _is_abstain(target),
        "prompt": [{"role": "system", "content": nlu.LLM_EXTRACT_SYSTEM},
                   {"role": "user", "content": row["text"]}],
        "completion": [{"role": "assistant", "content": answer}],
    }


def _is_abstain(target: dict[str, Any]) -> bool:
    return all(v is None for k, v in target.items() if k != "needs") and not target["needs"]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def build_split(rows: Iterable[dict[str, Any]], limit: int = 0, seed: int = 42) -> list[dict[str, Any]]:
    out = [build_example(r) for r in rows]
    if limit and len(out) > limit:
        out = random.Random(seed).sample(out, limit)  # seeded, order-stable subsample
    return out


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            n += 1
    return n


def make_sft_files(dataset_dir: Path, out_dir: Path, max_train: int = 0, max_val: int = 0,
                   seed: int = 42) -> dict[str, Any]:
    """Convert train/val jsonl into SFT jsonl files and return counts + samples."""
    stats: dict[str, Any] = {"splits": {}, "samples": []}
    for split, limit in (("train", max_train), ("val", max_val)):
        src = dataset_dir / f"{split}.jsonl"
        if not src.exists():
            raise FileNotFoundError(f"{src} missing: build it with scripts/build_nlu_dataset.py first")
        ex = build_split(read_jsonl(src), limit, seed)
        write_jsonl(out_dir / f"sft_{split}.jsonl", ex)
        abst = sum(1 for e in ex if e["abstain"])
        stats["splits"][split] = {"examples": len(ex), "abstain": abst,
                                  "abstain_share": round(abst / len(ex), 4) if ex else 0.0}
        if split == "train":
            rng = random.Random(seed)
            stats["samples"] = rng.sample(ex, min(3, len(ex)))
    return stats


# ---------------------------------------------------------------------------------------------------------------
# GPU stages (heavy imports live inside the functions)
# ---------------------------------------------------------------------------------------------------------------
def train(args: argparse.Namespace) -> Path:
    """QLoRA training. UNTESTED in this repository (needs the GPU, hours)."""
    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    if not torch.cuda.is_available():
        raise SystemExit("CUDA GPU required for QLoRA training")
    out = Path(args.out)
    adapter_dir = out / "adapter"
    bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                             bnb_4bit_compute_dtype=torch.bfloat16)
    tok = AutoTokenizer.from_pretrained(args.base_model)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(args.base_model, quantization_config=bnb, device_map={"": 0},
                                                 dtype=torch.bfloat16)
    model.config.use_cache = False
    lora = LoraConfig(r=args.lora_r, lora_alpha=args.lora_alpha, lora_dropout=args.lora_dropout,
                      target_modules=LORA_TARGETS, bias="none", task_type="CAUSAL_LM")
    data = load_dataset("json", data_files={"train": str(out / "sft_train.jsonl"),
                                            "validation": str(out / "sft_val.jsonl")})
    data = data.remove_columns([c for c in ("id", "lang", "abstain") if c in data["train"].column_names])
    cfg = SFTConfig(
        output_dir=str(out / "checkpoints"),
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        optim=args.optim,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_ratio=args.warmup_ratio,
        bf16=True,
        max_length=args.max_length,
        # prompt/completion records: the loss is taken on the assistant completion only.
        completion_only_loss=True,
        logging_steps=10,
        eval_strategy="steps",
        eval_steps=200,
        save_strategy="steps",
        save_steps=200,
        save_total_limit=2,
        seed=args.seed,
        report_to="none",
    )
    trainer = SFTTrainer(model=model, args=cfg, train_dataset=data["train"], eval_dataset=data["validation"],
                         processing_class=tok, peft_config=lora)
    trainer.train()
    trainer.model.save_pretrained(adapter_dir)
    tok.save_pretrained(adapter_dir)
    (out / "train_config.json").write_text(json.dumps(
        {**{k: getattr(args, k) for k in DEFAULTS}, "base_model": args.base_model, "targets": LORA_TARGETS},
        indent=1, sort_keys=True), encoding="utf-8")
    print(f"adapter saved to {adapter_dir}")
    return adapter_dir


def merge(args: argparse.Namespace) -> Path:
    """Merge the LoRA adapter into a bf16 copy of the base model (on CPU, so the GPU stays free)."""
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    out = Path(args.out)
    adapter_dir, merged_dir = out / "adapter", out / "merged"
    if not adapter_dir.exists():
        raise SystemExit(f"{adapter_dir} missing: run the train stage first")
    base = AutoModelForCausalLM.from_pretrained(args.base_model, dtype=torch.bfloat16, device_map={"": "cpu"},
                                                low_cpu_mem_usage=True)
    merged = PeftModel.from_pretrained(base, str(adapter_dir)).merge_and_unload()
    merged.save_pretrained(merged_dir, safe_serialization=True)
    AutoTokenizer.from_pretrained(args.base_model).save_pretrained(merged_dir)
    print(f"merged bf16 model saved to {merged_dir}")
    return merged_dir


MODELFILE_TEMPLATE = '''FROM ./{gguf}
TEMPLATE """{{{{- if .System }}}}<|im_start|>system
{{{{ .System }}}}<|im_end|>
{{{{ end }}}}{{{{- range .Messages }}}}<|im_start|>{{{{ .Role }}}}
{{{{ .Content }}}}<|im_end|>
{{{{ end }}}}<|im_start|>assistant
"""
SYSTEM """{system}"""
PARAMETER stop "<|im_end|>"
PARAMETER stop "<|im_start|>"
PARAMETER temperature 0
PARAMETER num_ctx 4096
'''


def modelfile_text(gguf_name: str) -> str:
    return MODELFILE_TEMPLATE.format(gguf=gguf_name, system=nlu.LLM_EXTRACT_SYSTEM.replace('"', "'"))


def gguf(args: argparse.Namespace) -> Path:
    """Convert the merged model with a user-supplied llama.cpp checkout and write the Ollama Modelfile."""
    out = Path(args.out)
    merged_dir = out / "merged"
    if not args.llama_cpp:
        raise SystemExit("--llama-cpp /path/to/llama.cpp is required for the gguf stage")
    root = Path(args.llama_cpp).expanduser()
    convert = root / "convert_hf_to_gguf.py"
    quant = next((p for p in (root / "build" / "bin" / "llama-quantize", root / "llama-quantize") if p.exists()),
                 None) or (Path(shutil.which("llama-quantize")) if shutil.which("llama-quantize") else None)
    if not convert.exists() or quant is None:
        raise SystemExit(f"need {convert} and a built llama-quantize (build llama.cpp first)")
    if not merged_dir.exists():
        raise SystemExit(f"{merged_dir} missing: run the merge stage first")
    ollama_dir = out / "ollama"
    ollama_dir.mkdir(parents=True, exist_ok=True)
    f16 = ollama_dir / "udyam-nlu-qwen-f16.gguf"
    q4 = ollama_dir / "udyam-nlu-qwen-q4_k_m.gguf"
    subprocess.run([sys.executable, str(convert), str(merged_dir), "--outfile", str(f16), "--outtype", "f16"],
                   check=True)
    subprocess.run([str(quant), str(f16), str(q4), "Q4_K_M"], check=True)
    f16.unlink(missing_ok=True)
    (ollama_dir / "Modelfile").write_text(modelfile_text(q4.name), encoding="utf-8")
    print(f"wrote {q4} and {ollama_dir / 'Modelfile'}\n"
          f"  cd {ollama_dir} && ollama create {OLLAMA_NAME} -f Modelfile\n"
          f"  UDYAM_OLLAMA_MODEL={OLLAMA_NAME} .venv/bin/python scripts/eval_advisor_nlu.py --providers none,ollama")
    return q4


# ---------------------------------------------------------------------------------------------------------------
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="build + validate the SFT jsonl and print counts/samples; no torch import, no download")
    ap.add_argument("--stages", default="dataset,train,merge", help="comma list of dataset,train,merge,gguf")
    ap.add_argument("--dataset-dir", default=str(DATASET_DIR))
    ap.add_argument("--out", default=str(OUT_DIR))
    ap.add_argument("--base-model", default=BASE_MODEL)
    ap.add_argument("--llama-cpp", default=None, help="path to a llama.cpp checkout (gguf stage)")
    ap.add_argument("--max-train", type=int, default=0, help="seeded subsample of train examples (0 = all)")
    ap.add_argument("--max-val", type=int, default=500, help="seeded subsample of val examples (0 = all)")
    ap.add_argument("--lora-r", type=int, default=DEFAULTS["lora_r"])
    ap.add_argument("--lora-alpha", type=int, default=DEFAULTS["lora_alpha"])
    ap.add_argument("--lora-dropout", type=float, default=DEFAULTS["lora_dropout"])
    ap.add_argument("--batch-size", type=int, default=DEFAULTS["batch_size"])
    ap.add_argument("--grad-accum", type=int, default=DEFAULTS["grad_accum"])
    ap.add_argument("--max-length", type=int, default=DEFAULTS["max_length"])
    ap.add_argument("--epochs", type=float, default=DEFAULTS["epochs"])
    ap.add_argument("--lr", type=float, default=DEFAULTS["lr"])
    ap.add_argument("--warmup-ratio", type=float, default=DEFAULTS["warmup_ratio"])
    ap.add_argument("--optim", default=DEFAULTS["optim"])
    ap.add_argument("--seed", type=int, default=DEFAULTS["seed"])
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    stages = ["dataset"] if args.dry_run else [s.strip() for s in args.stages.split(",") if s.strip()]
    unknown = set(stages) - {"dataset", "train", "merge", "gguf"}
    if unknown:
        raise SystemExit(f"unknown stages: {sorted(unknown)}")
    out = Path(args.out)
    if "dataset" in stages:
        stats = make_sft_files(Path(args.dataset_dir), out, args.max_train, args.max_val, args.seed)
        for split, s in stats["splits"].items():
            print(f"{split}: {s['examples']} examples, {s['abstain']} abstain ({s['abstain_share']:.1%})")
        print(f"wrote {out / 'sft_train.jsonl'} and {out / 'sft_val.jsonl'}")
        for i, ex in enumerate(stats["samples"], 1):
            print(f"--- sample {i} [{ex['lang']}] {ex['prompt'][1]['content']}\n    -> {ex['completion'][0]['content']}")
        if args.dry_run:
            print("dry run: all assistant messages parse, match the schema and survive nlu.sanitize_llm; "
                  "no GPU stage was run")
    if "train" in stages:
        train(args)
    if "merge" in stages:
        merge(args)
    if "gguf" in stages:
        gguf(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
