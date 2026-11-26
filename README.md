# Udyam Digital

Udyam Digital is a working prototype of a digital-first acquisition and onboarding journey for Indian micro, small and medium businesses, built for the Airtel SYNC / YTL Hackathon 2026, Enterprise Track A (fictional operator "Accel Telecom", B2B arm "Accel Business"). A shop or clinic owner describes the business by chat or voice in their own language; a conversational advisor recommends a bundle from the 25-product catalogue with one transparent monthly price; Smart KYC reads and cross-checks GST, Udyam, signatory and address documents in about a second under a DPDP-compliant consent flow; and an order tracker plus a partner back-office (propensity-ranked recovery queue) close the loop. All data is synthetic.

## Features mapped to the brief

| Brief | What is built | Where |
|---|---|---|
| **Advisor** (GenAI assistant, plain-language reasons) | Dialog state machine with LLM slot extraction (or the on-host fine-tuned `local_nlu` encoder, no external API) and phrasing in 10 languages (EN, HI, MR, GU, TA, TE, KN, BN, PA, ML), voice input and read-aloud, deterministic recommender so the LLM can never pick an ineligible product; fibre check by pincode before the quote (5G AirFiber where fibre isn't available) and today's spend vs the bundle | `backend/app/advisor`, `backend/app/catalogue`, `/advisor/` |
| **Quote and checkout** (single price, toggles) | Live repricing with add-on toggles and contract length, GST breakdown, dependency and eligibility rules, 1-page PDF with QR in all 10 languages (vendored Noto fonts, HarfBuzz shaping), read-only share link | `backend/app/quote`, `/quote/`, `/q/` |
| **Smart KYC** (extraction, validation, mocked lookups, consent) | Versioned consent notice in 10 languages, preprocessing (blur gate, deskew), Tesseract OCR, parsers, validators, GSTIN/Udyam registry lookups, cross-document checks, decision with remediation. Matches **12/12** adjudicated K01-K12 specimens at about 1 s each | `backend/app/kyc`, `/kyc/` |
| **Tracker** | Milestones, SLA-based ETA, install slot with reschedule, simulated WhatsApp Cloud API and DLT SMS notifications | `backend/app/orders`, `/track/` |
| Stretch: **voice / WhatsApp front end** | Browser speech input and output; WhatsApp Business simulator emitting Cloud-API-shaped text, button, list and document messages | `backend/app/whatsapp`, `/whatsapp/` |
| Stretch: **back-office view for leads the advisor could not close** | Partner portal with dashboard, ranked triage queue, lead detail, referral link and QR, attribution and retention-linked commissions (half on activation, half after 6 months) | `backend/app/partner`, `/partner/` |
| Stretch: **propensity score** | Logistic regression on the 5,000 historical leads (7 features, ROC-AUC 0.73, top-10% lift 2.4x in 5-fold CV), with model card and explanations | `backend/app/ml`, `GET /api/v1/leads/model-card` |
| Judge tooling | Console with health, K01-K12 benchmark, advisor NLU benchmark (145 labelled messages, provider ablation), sample multilingual prompts, order simulator | `/demo/` |

The five key questions of the case are answered with data in the business case deck (`deliverables/business_case/`); the funnel facts it uses come from `data/ground_truth/leads_insights.json` (7.36% lead-to-activation, 17.6 days, 3.0 follow-up calls, blended CAC INR 15,053).

## Screenshots

| | | |
|---|---|---|
| Landing<br>![landing](frontend/docs/screenshots/home-desktop.png) | Advisor<br>![advisor](frontend/docs/screenshots/advisor-desktop.png) | Quote<br>![quote](frontend/docs/screenshots/quote-desktop.png) |
| Advisor, Hindi (mobile)<br>![advisor hi](frontend/docs/screenshots/advisor-mobile-rec-hi.png) | KYC consent (mobile)<br>![consent](frontend/docs/screenshots/kyc-consent-mobile.png) | KYC approved, Hindi (mobile)<br>![k12](frontend/docs/screenshots/kyc-k12-hi-mobile.png) |
| KYC rejected K01<br>![k01](frontend/docs/screenshots/kyc-k01-desktop.png) | Expired bill K11 (mobile)<br>![k11](frontend/docs/screenshots/kyc-k11-mobile.png) | Order tracker<br>![track](frontend/docs/screenshots/track-desktop.png) |
| WhatsApp simulator<br>![wa](frontend/docs/screenshots/whatsapp-desktop.png) | Partner triage<br>![partner](frontend/docs/screenshots/partner-desktop.png) | Judge console<br>![demo](frontend/docs/screenshots/demo-desktop.png) |

More in [`frontend/docs/screenshots/`](frontend/docs/screenshots/) (Tamil, Hindi and mobile variants, privacy notice, partner dashboard).

## Architecture

![architecture](deliverables/architecture/architecture.png)

Full diagram: [`architecture.svg`](deliverables/architecture/architecture.svg) (vector), [`architecture.md`](deliverables/architecture/architecture.md) (Mermaid version and flow list). Module contracts and the HTTP API are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md); eligibility and pricing rules in [`docs/ADVISOR_RULES.md`](docs/ADVISOR_RULES.md); KYC ground truth in [`docs/KYC_GROUND_TRUTH.md`](docs/KYC_GROUND_TRUTH.md).

## Quick start (local)

Requirements: Python 3.12, Node 22, Tesseract OCR (`tesseract-ocr`, with `eng` and `hin` data) on the PATH, and optionally [Ollama](https://ollama.com) for the local LLM.

```bash
# 1. Backend + frontend dependencies (uses uv; see Makefile)
make setup            # = cd backend && uv venv --python 3.12 .venv && uv pip install -r requirements-dev.txt; cd frontend && npm install

# 2. Settings (optional; defaults work for a local demo)
cp .env.example .env

# 3. Run
make api              # FastAPI on http://localhost:8000  (Swagger at /api/docs)
make web              # Next.js dev server on http://localhost:3000
```

Without `make`: `cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000` and `cd frontend && npm run dev`.

**LLM provider** is one switch, `UDYAM_LLM_PROVIDER`:

| Value | Behaviour |
|---|---|
| `ollama` (default in `.env.example`) | Local open model; developed on an RTX 3060 6 GB. `ollama pull qwen2.5:3b` (primary, `UDYAM_OLLAMA_MODEL`) and `ollama pull llama3.2:3b` (alternative). Data never leaves the machine |
| `bedrock` | Claude through Amazon Bedrock using the AWS credentials / instance role (`UDYAM_BEDROCK_MODEL`, `UDYAM_AWS_REGION`) |
| `anthropic` | Claude through the Anthropic API (`ANTHROPIC_API_KEY`, `UDYAM_ANTHROPIC_MODEL`) |
| `gemini` | Gemini Flash through the Google AI Studio free tier (`UDYAM_GEMINI_API_KEY` or `GEMINI_API_KEY`; `UDYAM_GEMINI_MODEL`, default `gemini-3.5-flash-lite`, the low-cost Gemini 3 model; `gemini-3.6-flash` is the stronger alternative; `UDYAM_GEMINI_THINKING_LEVEL`, default `minimal`, becomes `low` on models that reject it). The free tier caps requests per minute and per day; when Google refuses, the advisor rests the LLM for a minute and uses templates. Google may use free-tier prompts to improve its products, so use a paid key for real customer data |
| `local_nlu` | Fine-tuned multilingual encoder (INT8 ONNX, 71 MB) on the host CPU: fills slot gaps only, never writes text (the 10-language templates are used), no network, no key. Build it with `make nlu-setup nlu-dataset nlu-train`; see [On-host multilingual NLU](#on-host-multilingual-nlu-local_nlu) |
| `none` | Deterministic templates, zero cost. Same bundles and prices; wording is less natural |

If the provider is down or returns invalid output, the advisor falls back to the template path automatically. Check `GET /api/v1/health` for the active provider and OCR engine.

## Docker

```bash
docker compose up --build        # one image: API + static frontend on http://localhost:8000
```

The compose file uses host networking on Linux so the container can reach a native Ollama at `localhost:11434` (see the comments in `docker-compose.yml` for macOS / Windows). State lives in the `udyam-var` volume; `docker compose down -v` resets it.

The image runs with `UDYAM_ENV=prod`, which never accepts the public `demo-admin-token`. Export `UDYAM_ADMIN_TOKEN=<your secret>` before `docker compose up`, or read the generated one with `docker compose logs app | grep "Admin token"`, and enter it in the `/demo/` order simulator.

## Deploy on AWS

`infra/aws/udyam-aws.sh` drives `infra/aws/cloudformation.yaml`: one EC2 instance running the Docker image behind CloudFront (free HTTPS on `*.cloudfront.net`, needed for camera and microphone in the browser), secrets in SSM Parameter Store, IMDSv2, no SSH, encrypted EBS, Bedrock via the instance role, budget alarms. Defaults to `ap-south-1` (Mumbai).

```bash
export AWS_REGION=ap-south-1
ALERT_EMAIL=you@example.com infra/aws/udyam-aws.sh deploy   # first deploy, about 10-15 min (CloudFront)
infra/aws/udyam-aws.sh release     # rebuild image and roll the instance (about 3 min)
infra/aws/udyam-aws.sh status      # URL, instance state, health
infra/aws/udyam-aws.sh pause       # stop the instance to save credits (EBS + IP kept)
infra/aws/udyam-aws.sh resume
infra/aws/udyam-aws.sh logs        # tail container logs through SSM
infra/aws/udyam-aws.sh set-llm bedrock|anthropic|none
infra/aws/udyam-aws.sh destroy     # delete stack, ECR repository, SSM parameters
```

Needs AWS CLI v2 (configured), Docker with buildx, openssl and curl. Optional env: `LLM_PROVIDER`, `INSTANCE_TYPE` (t3.small | t3.medium | t3.large), `MONTHLY_BUDGET_USD` (default 50), `ANTHROPIC_API_KEY`.

| Item (ap-south-1, t3.medium) | Approx. USD per month |
|---|---|
| EC2 t3.medium on demand | about 33 |
| EBS gp3 20 GB (encrypted) | about 2 |
| Public IPv4 / Elastic IP | about 4 |
| CloudFront (PriceClass_200), SSM, ECR | about 0 at demo traffic |
| **Total with `LLM_PROVIDER=none`** | **about 38** |
| Paused (instance stopped) | about 5 (EBS + IP), per the script |
| Bedrock / Anthropic tokens | pay per use; none when provider is `none` |

These are list-price estimates for planning, not a quote; check the AWS pricing calculator. The budget alarm fires at 50 / 80 / 100% of `MONTHLY_BUDGET_USD`.

**Bedrock model access:** before using `bedrock`, enable access to the Claude model in the Bedrock console for the deployment region (Model access), and make sure `UDYAM_BEDROCK_MODEL` / the `BedrockModel` stack parameter matches a model id available there. The instance role already allows `bedrock-mantle:CreateInference` (the Messages-API endpoint used by `AnthropicBedrockMantle`) and `bedrock:InvokeModel`. Check that your AWS promotional credits cover third-party models on Bedrock; if not, use `none` (zero cost) or the Anthropic API.

## On-host multilingual NLU (`local_nlu`)

The advisor used to call a hosted LLM (Gemini/Claude) to fill the slots its regex extractor missed. `local_nlu`
replaces that with a fine-tuned `multilingual-e5-small` encoder exported to INT8 ONNX. It runs on the t3.small CPU
next to Tesseract, with no API key, no network call and no customer text leaving the host. It only fills gaps
(business type or "not a business", GSTIN/Udyam status, needs; city is opt-in). The deterministic extractor still
wins every slot it finds; eligibility, the recommender, pricing and KYC are untouched. The model was trained only on
synthetic, hand-written template text in 10 languages + Hinglish, with no customer messages, KYC data or PII (DPDP).
Details, reproducible build and model card: [`docs/nlu/`](docs/nlu/README.md).

**Benchmark.** 145 hand-labelled owner messages (`backend/tests/fixtures/advisor_nlu_eval.json`): 13–14 per language
(en, hi, Hinglish, mr, gu, pa, bn, ta, te, kn, ml), including the 29 advisor scenarios, unseen business slang, needs
said without keywords, speech-to-text noise, and 35% abstention cases (mic checks, off-topic chatter, messages that
never mention GST/Udyam/needs). Each message runs through the production turn path (small-talk filter, deterministic
extraction, provider gap fill, `nlu.merge`); bundle parity feeds the extracted profile into the real recommender and
compares it with the bundle for the gold profile. `make advisor-eval ARGS="--providers none,local_nlu,ollama,gemini --cache"`

| Provider | Slot micro-F1 | Slot F1 on phrasing the rules miss (79 cases) | Bundle parity | Chatter rejected | Hallucinated GST / Udyam / needs added by the model | Wrong cities added | p95 latency |
|---|---|---|---|---|---|---|---|
| `none` (rules only) | 0.778 | 0.558 | 75.9% | 95.8% | – | – | 3 ms per turn |
| **`local_nlu`** (shipped defaults) | **0.824** | **0.668** | **82.1%** | **100%** | **0 / 0 / 0** | 0 (city fills off) | **10.6 ms** per call, 1 CPU thread |
| `local_nlu` with `UDYAM_LOCAL_NLU_CITY=on` | 0.837 | 0.700 | 82.1% | 100% | 0 / 0 / 0 | 3 (of 14 filled) | 9.8 ms |
| `ollama` qwen2.5:3b | 0.794 | 0.630 | 77.2% | 83.3% | 0 / 0 / 0 | 11 (of 27 filled) | 2,247 ms per call on an RTX 3060 GPU |
| `gemini` | not measured: no API key on the build machine (run the command above with `GEMINI_API_KEY` set) | | | | | | |

End-to-end unstated-slot hallucination (GST 3.1%, Udyam 0%, needs 4.2%) is the same for every provider: it comes from
the deterministic extractor (e.g. "my CA handles the GST work" read as having a GSTIN), which always wins the merge.

Bundle parity by language, `none` -> `local_nlu`: en 92.9% -> 78.6%, hi 74.1% -> 81.5%, mr 76.9% -> 84.6%,
gu 76.9% -> 92.3%, pa 84.6% -> 76.9%, bn 69.2% -> 84.6%, ta 69.2% -> 76.9%, te 61.5% -> 84.6%, kn 76.9% -> 84.6%,
ml 76.9% -> 76.9%. Gates met: slot F1 on unseen phrasing and overall bundle parity beat `none`; model-added
hallucination 0% (budget 1%); chatter rejection 100%; p95 <= 200 ms; artifact <= 350 MB. Gate **not** met: parity
>= `none` in every language. Overall 14 cases gain a correct bundle and 5 lose one (net: English -2, Punjabi -1,
Malayalam 0). Four losses are a count of unfamiliar nouns read as a chain ("cloud kitchen, 6 guys", "car garage,
3 mechanics", "homestay, 5 rooms", "20-25 people and 2 godowns"); one is a tractor-parts showroom filed as
manufacturing. In each, `none` found no business type at all and its default (a single micro business) happened to
be right. The benchmark guided
four rounds of training-data fixes, so it is a development set; see [`docs/nlu/`](docs/nlu/README.md).

**Footprint** (Docker image, `--cpus=2 --memory=2g`, the t3.small shape): model + tokenizer add 269 MB RSS, the
provider answers in p50 5.5 ms / p95 9.1 ms, and the container peaks at 701 MB while the K01–K12 KYC benchmark (12/12)
and 4 parallel advisor conversations run at once (budget 1.4 GB). Starved to 0.4 CPU (a t3.small out of burst
credits) the provider still answers in p95 67 ms. The image grows from 1.12 GB to 1.26 GB and ships no torch.

**Switching the live AWS host:** build the model locally (`make nlu-train`), then
`infra/aws/udyam-aws.sh release` (the image is built from your working tree, so it includes
`backend/var/ml/nlu_onnx`) and `infra/aws/udyam-aws.sh set-llm local_nlu`. `GET /api/v1/health` then shows
`"llm": {"provider": "local_nlu", "available": true}`. Settings: `UDYAM_LOCAL_NLU_DIR` (the image sets
`/app/models/nlu_onnx`), `UDYAM_LOCAL_NLU_THREADS` (default 1, keeps a vCPU free for Tesseract),
`UDYAM_LOCAL_NLU_CITY` (default off), `UDYAM_ADVISOR_TRUST_NEEDS` (auto: trust the model's needs when its card passed
the precision gate).

Deterministic-extractor issues the benchmark exposed and that are **not** fixed here (they would change provider
`none`): native-script "not yet / pending / will apply" GST answers read as *yes* in several languages; Kannada
"ಚೆನ್ನಾಗಿ" ("well") matched as Chennai; native-script Navi Mumbai resolved to Mumbai; Tamil "laptop" read as a lab.
Fixed (with tests): Indic business replies were mangled ("ಆಪ್ಟಿಕಲ್ ಶಾಪ್" became "ಆಪ ಟ ಕಲ ಶ ಪ"); "ek minute" was
taken as a staff count of 1; native-script mic checks became the business type; GST/Udyam evidence checks missed
spaced, dotted and Punjabi spellings.

## Testing

```bash
cd backend && .venv/bin/python -m pytest -q -p no:cacheprovider     # or: make test
# last run: 1,273 tests, all passing
cd backend && .venv/bin/python -m scripts.run_kyc_benchmark          # or: make kyc-benchmark
# K01-K12: 12/12 decisions match our own adjudicated expected results (the judges hold the official key) (about 1 s per application)
cd backend && .venv/bin/python -m scripts.eval_advisor_nlu --providers none --check   # or: make advisor-eval
# advisor NLU benchmark; --check fails if the rules-only extractor regresses below the published snapshot
cd frontend && npm run typecheck
```

CI (`.github/workflows/ci.yml` at the repository root) runs the backend tests, the KYC benchmark, the NLU parity check,
the frontend typecheck and build, and a Docker build with a health check.

**Real-browser end-to-end test** (puppeteer-core driving the system Chrome): build the static
export, serve it from FastAPI on :8080, then run the whole journey (Hindi advisor -> quote with
add-ons -> accept -> DPDP consent -> upload the four K12 documents -> APPROVED -> order -> tracker
to activation -> partner triage -> /demo/ benchmark -> WhatsApp):

```bash
cd frontend && npm run build
cd ../backend && UDYAM_FRONTEND_DIST=../frontend/out UDYAM_VAR_DIR=$(mktemp -d) UDYAM_LLM_PROVIDER=none \
  UDYAM_PUBLIC_BASE_URL=http://localhost:8080 UDYAM_CORS_ORIGINS='["http://localhost:8080"]' \
  .venv/bin/uvicorn app.main:app --port 8080 &
cd ../frontend && npm run e2e        # or: make e2e  (screenshots: frontend/docs/screenshots/e2e-*.png)
```

**Clean state before recording the demo:** stop the API, run `make reset-demo` (wipes only
`backend/var/udyam.db` + uploads, keeps the encryption key and model, seeds 5 demo partner
journeys), then start the API again.

The benchmark is also served at `GET /api/v1/kyc/benchmark` and shown on the `/demo/` console. Tests cover the rules engine, advisor dialog and NLU, quotes and pricing, the KYC validators and API, orders, partner triage, the ML model, the WhatsApp simulator and platform behaviour. `make train` retrains the propensity model.

## Project structure

```
backend/app/      core (config, db, clock, privacy, events) | catalogue | quote | advisor | whatsapp
                  kyc | orders | ml | partner | system | schemas
backend/tests/    pytest suites and fixtures (advisor scenarios, KYC expected results)
backend/scripts/  run_kyc_benchmark.py, train_model.py, export_insights.py
frontend/         Next.js 14 static export (customer app, partner portal, demo console)
data/             synthetic dataset, KYC specimen images, ground_truth/ JSON
docs/             case study, architecture, advisor rules, KYC ground truth
infra/aws/        CloudFormation template and the deploy script
deliverables/     architecture/, privacy_note/, demo/, business_case/, analysis/
Dockerfile, docker-compose.yml, Makefile, .env.example
```

## Data notes

- Everything is synthetic: businesses, people, GSTIN / Udyam numbers and documents are fictional (see `data/DATASET_README.md`).
- Datasets: 25 products, 5,000 leads (one quarter, Apr-Jun 2026), mock GSTIN registry 3,534 and Udyam registry 2,723 records, 47 specimen images for K01-K12.
- **Reference date is 2026-07-15.** Every date rule (KYC recency, quote validity, ETAs) uses the business clock in `app/core/clock.py`, never the wall clock, so results are reproducible. Audit timestamps use real UTC.

## Key design decisions

1. **Deterministic core, generative surface.** Eligibility, recommendation, pricing, KYC decisions and SLA dates are plain tested Python. The LLM only extracts structured slots from free text and phrases the explanation; if it fails the template path yields the same facts.
2. **Business clock.** One reference date for all business logic keeps the demo and the tests stable.
3. **Privacy by design (DPDP Act 2023).** Consent before any document is read; purpose limited to telecom KYC; raw images processed in memory, encrypted copy only for manual review and purged after 30 days; masking in API responses and logs; Fernet encryption at rest; salted hashes for IP and user agent; withdrawal erases data; documents never go to an LLM. Details in the privacy note.
4. **One journey ID** threads advisor, quote, KYC, order and activation, which powers the tracker, the funnel analytics and partner triage.
5. **Channels add to partners, not replace them.** Partner referral links, attribution and a propensity-ranked recovery queue route leads the digital journey could not close back to the field force.

## Deliverables index

| Submission item | File |
|---|---|
| Working prototype and repo | this repository; demo video script in [`deliverables/demo/DEMO_SCRIPT.md`](deliverables/demo/DEMO_SCRIPT.md) |
| Solution architecture diagram | [`deliverables/architecture/architecture.svg`](deliverables/architecture/architecture.svg), [`.png`](deliverables/architecture/architecture.png), [`.md`](deliverables/architecture/architecture.md) |
| Business case (7 slides, PDF + PPTX, as the submission form asks) | [`deliverables/business_case/`](deliverables/business_case/) |
| 1-page data privacy and security note | [`deliverables/privacy_note/DPDP_Privacy_Note.pdf`](deliverables/privacy_note/DPDP_Privacy_Note.pdf) (and `.docx`) |
| Supporting analysis | [`deliverables/analysis/`](deliverables/analysis/) |
