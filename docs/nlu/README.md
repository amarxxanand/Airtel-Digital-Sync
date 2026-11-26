# On-host multilingual NLU (`local_nlu`)

A fine-tuned multilingual encoder that fills the gaps the deterministic extractor (`backend/app/advisor/nlu.py`)
leaves in an owner's message: the business type (or "this is not a business"), city, GSTIN / Udyam status and
needs. It runs on the CPU of the t3.small that hosts the app, as INT8 ONNX through onnxruntime + tokenizers, with
no network call and no text generation. Product choice, eligibility, pricing and KYC stay in the deterministic
engine; the model's output goes through the same `nlu.merge` guards as every LLM (deterministic values win,
a GST/Udyam yes/no needs GST/Udyam words in the message, inferred needs only from trusted providers).

Shipped model: `udyam-nlu-me5s-int8:1.1.41bdd402` (card: [`nlu_model_card.json`](nlu_model_card.json)).

## Pipeline

| Step | Code | Output |
|---|---|---|
| Label space (single source of truth) | `backend/app/advisor/nlu_labels.py` | 42 business classes (38 canonical types + `other:<segment>`), 41 city classes (40 catalogue cities + none), GST / Udyam (unknown / true / false), 20 need tags |
| Synthetic dataset | `backend/scripts/build_nlu_dataset.py` + hand-written packs `backend/scripts/nlu_data/lang_*.py` (en, hi, Hinglish, mr, gu, pa, bn, ta, te, kn, ml) | `backend/var/ml/nlu_dataset/{train,val,test}.jsonl` + `manifest.json` |
| Train, calibrate, export, quantise, benchmark, card | `backend/scripts/train_advisor_nlu.py` (needs `.venv-train`, GPU optional) | `backend/var/ml/nlu_onnx/{model.onnx,tokenizer.json,nlu_model_card.json}` |
| Runtime provider | `backend/app/advisor/llm/local_nlu.py` (`UDYAM_LLM_PROVIDER=local_nlu`) | `complete_json()` in the `nlu.LLM_EXTRACT_SCHEMA` shape |
| Benchmark | `backend/scripts/eval_advisor_nlu.py` on `backend/tests/fixtures/advisor_nlu_eval.json` | `backend/var/ml/advisor_eval.json`, published snapshot `data/ground_truth/advisor_eval.json` (served at `GET /api/v1/advisor/benchmark` and on `/demo/`) |

## Reproduce the build

```bash
make nlu-setup                      # backend/.venv-train: requirements-train.txt (torch, transformers, onnx, ...)
make nlu-dataset                    # deterministic: same files, same sha256 on every run
make nlu-train                      # ~6 min on an RTX 3060 Laptop GPU (CPU works, much slower)
make advisor-eval ARGS="--providers none,local_nlu"
```

The production image never installs `requirements-train.txt`. `docker build` (and `infra/aws/udyam-aws.sh release`,
which builds on the operator's machine) copies the three artifacts from `backend/var/ml/nlu_onnx/` into
`/app/models/nlu_onnx/`; without them the image still builds and `local_nlu` reports `available: false`, so the
advisor behaves exactly like provider `none`.

Recorded for the shipped model:

| | |
|---|---|
| Base model | `intfloat/multilingual-e5-small`, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3` |
| Dataset | generator `build_nlu_dataset/4`, seed 13; train 25,574 / val 3,232 / test 2,822; 35.7% pure abstention; sha256 train `41bdd402fc32b2fe…`, val `c09f703f9dc7eb59…`, test `ae127d3d3b473170…` |
| Training | 6 epochs, batch 32, AdamW (encoder 5e-5, heads 1e-3), bf16, seed 13, best epoch by validation loss; 294 s on an RTX 3060 Laptop GPU |
| Libraries | torch 2.15.0, transformers 5.24.1, tokenizers 0.23.3, onnx 1.23.2, onnxruntime 1.32.0 (export), 1.31.1 / 1.32.0 (runtime) |
| Artifact | `model.onnx` 70.7 MB (sha256 `ddb708caa610047e…`), `tokenizer.json` 4.9 MB (`1afae92b4a4db809…`) |

Design choices worth knowing:
- **Pooled-feature standardisation.** e5 sentence vectors are strongly anisotropic; without a fixed per-dimension
  standardisation of the pooled vector the needs and city heads did not learn at all (validation loss 2.64 vs 0.20).
  It is folded exactly into the head weights before export, so the ONNX graph is plain encoder -> masked mean
  pooling -> one Linear per head.
- **Restricted vocabulary.** The full 250k-piece XLM-R tokenizer alone costs ~290 MB RSS. The shipped tokenizer keeps
  the 126,439 pieces made of Latin, the nine Indic scripts, punctuation, symbols and emoji (word embeddings sliced to
  match). It produces identical ids to the base tokenizer on every validation, test and benchmark text.
- **Calibration on validation only.** Per-tag need thresholds, the business, GST/Udyam and city thresholds are tuned
  on the validation split; the test split and the benchmark never drive a threshold.
- **INT8 gate.** Dynamic INT8 quantisation must agree with the fp32 model on >= 98% of decisions per head
  (shipped: 99.0–99.96% on test); otherwise the trainer refuses to ship `model.onnx`.
- **`trust_needs`.** The card sets it only if, on the held-out test split, needs fire on <= 1% of examples whose gold
  needs are empty and micro precision is >= 0.9 (shipped: 0.6% and 0.983). Only then does `UDYAM_ADVISOR_TRUST_NEEDS=auto`
  merge the model's needs.
- **City fills are opt-in** (`UDYAM_LOCAL_NLU_CITY=on`). On the benchmark the model filled 11 cities correctly but
  mapped 3 unseen towns to look-alike catalogue cities (Patiala -> Patna, Tiruppur -> Thiruvananthapuram,
  Kozhikode -> Kochi). A wrong city silently changes tier and state, so product eligibility, while a missed city only
  costs one question; by default only the deterministic extractor sets the city.

## Held-out test split (synthetic, unseen templates), INT8 model with validation thresholds

| Head | Result |
|---|---|
| needs | P 0.983 / R 0.988 / F1 0.985; fires on 0.6% of no-need examples |
| business stated | F1 0.994 |
| business type | decoded accuracy 0.961, segment accuracy 0.992 |
| GST / Udyam | F1 0.999 / 0.985 |
| city (catalogue cities) | F1 0.996 |

These numbers are in-distribution (same authors, unseen templates). The benchmark below is the honest
out-of-distribution measure.

## Development history and how the benchmark was used

The benchmark was written independently of the training content (the content authors never saw it, and the
builder drops any generated text within char-trigram Jaccard 0.8 of a benchmark text), but it was used for error
analysis between four training rounds, so treat it as a development set, not a pristine test set:

1. v1: needs head nearly dead -> added the pooled-feature standardisation.
2. v1 -> v2: confident segment errors on unseen niche businesses -> content pass adding single-property lodging and
   wholesale trading categories, harder "mentioned but not requested" need distractors and busy/hold-on chatter.
   `trust_needs` went from false (1.59% FP) to true (0.16%).
3. v2 -> v3: a staff count next to an unknown business read as a chain -> traced to sampling sparsity (some phrases
   had no training example); the builder now guarantees every trainable phrase >= 3 training examples.
4. v3 -> v4: unknown towns mapped to catalogue cities -> 330 real towns outside the catalogue added to the content
   with city label null (benchmark towns excluded); wrong city fills fell from 13 to 3, and city fills became opt-in.

Phrases from the brief's own examples ("car garage", "pathology centre") occur in both the training content and the
benchmark; the benchmark's `oov` tag means "the deterministic extractor misses it", not "the model never saw the word".
