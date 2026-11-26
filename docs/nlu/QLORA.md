# Optional bonus: QLoRA Qwen2.5-3B vs the ONNX encoder

`backend/scripts/finetune_qwen_lora.py` fine-tunes `Qwen/Qwen2.5-3B-Instruct` on the same synthetic dataset as the
shipped `local_nlu` encoder, so the GPU "generative" approach can be benchmarked against the CPU "encoder" approach
on the same eval fixture. It is an offline experiment: a 3B model does not fit the t3.small budget and is never
shipped.

**Status: the GPU path (train, merge, gguf) is untested here.** Real training takes hours on the shared RTX 3060 6 GB
and was not run. Only the dry run (dataset conversion and validation) is tested, by
`backend/tests/test_finetune_qwen_lora.py`. No metrics for the fine-tuned model exist yet.

## What it does
- Chat SFT examples: system = `nlu.LLM_EXTRACT_SYSTEM`, user = the message, assistant = compact JSON with all 9
  `LLM_EXTRACT_SCHEMA` keys. Business label -> canonical name; `other:<segment>` -> `nlu_labels.GENERIC_BUSINESS`;
  city, `has_gstin`, `has_udyam`, `needs` copied; numbers and `current_internet` always null; abstention rows ->
  all-null JSON with `needs: []`. Every assistant message is checked to parse, match the schema and survive
  `nlu.sanitize_llm` unchanged.
- QLoRA: 4-bit nf4 double-quant base, bf16 compute, LoRA r16 / alpha32 / dropout 0.05 on all linear projections,
  trl `SFTTrainer` with loss on the assistant completion only, gradient checkpointing, paged 8-bit AdamW, batch 1 x
  grad-accum 16, max length 384, 1 epoch.
- Merge the adapter into a bf16 model (CPU, about 7 GB host RAM), optionally convert to GGUF Q4_K_M with a
  llama.cpp checkout you supply, and write an Ollama `Modelfile` (ChatML template, temperature 0).

## Run
```bash
cd udyam-digital/backend
.venv/bin/python scripts/finetune_qwen_lora.py --dry-run            # validate data, prints counts + 3 samples
# training venv: uncomment the QLoRA block in requirements-train.txt, then
.venv-train/bin/pip install peft trl bitsandbytes accelerate datasets
.venv-train/bin/python scripts/finetune_qwen_lora.py --stages dataset,train,merge   # --max-train 8000 to shorten
.venv-train/bin/python scripts/finetune_qwen_lora.py --stages gguf --llama-cpp ~/src/llama.cpp
cd var/ml/qlora/ollama && ollama create udyam-nlu-qwen -f Modelfile
UDYAM_OLLAMA_MODEL=udyam-nlu-qwen .venv/bin/python scripts/eval_advisor_nlu.py --providers none,local_nlu,ollama
```
Stop other GPU jobs and Ollama models first. Outputs live under `backend/var/ml/qlora/` (git-ignored build area).
The eval's `ollama` column then measures the fine-tuned model; compare it with `local_nlu` before drawing any
conclusion.
