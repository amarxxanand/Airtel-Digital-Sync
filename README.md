# Udyam Digital

A digital-first acquisition and onboarding journey for Indian micro, small and medium businesses, built for the Airtel SYNC / YTL Hackathon 2026, Enterprise Track A (fictional operator "Accel Telecom", B2B arm "Accel Business").

A shop or clinic owner describes their business by chat or voice in their own language. The advisor recommends a bundle from a 25-product catalogue with one transparent monthly price. Smart KYC reads and cross-checks GST, Udyam, signatory and address documents in seconds, under a DPDP-compliant consent flow. An order tracker and a partner back-office close the loop. All data is synthetic.

**Live demo:** [dbdpvev3fjzmj.cloudfront.net](https://dbdpvev3fjzmj.cloudfront.net)

## Features

| Area | What it does |
|---|---|
| **Advisor** | Conversational advisor in 10 languages (EN, HI, MR, GU, TA, TE, KN, BN, PA, ML) with voice input and read-aloud. A deterministic recommender picks the bundle, so the language model can never choose an ineligible product. Checks fibre availability by pincode (5G AirFiber fallback) and compares today's spend with the bundle. |
| **Quote and checkout** | Live repricing with add-ons and contract length, GST breakdown, dependency and eligibility rules, a one-page PDF quote with QR in all 10 languages, and a read-only share link. |
| **Smart KYC** | Versioned consent notice, image preprocessing (blur gate, deskew), Tesseract OCR, field parsers and validators, GSTIN and Udyam registry lookups, cross-document checks, and a decision with clear next steps. Matches 12/12 adjudicated test applicants (K01–K12). |
| **Order tracker** | Milestones, SLA-based ETA, install slot with reschedule, and simulated WhatsApp and SMS notifications. |
| **WhatsApp channel** | WhatsApp Business simulator that sends Cloud-API-shaped text, button, list and document messages. |
| **Partner portal** | Dashboard, propensity-ranked recovery queue for leads the digital journey could not close, lead detail, referral link and QR, and retention-linked commissions. |
| **Propensity model** | Logistic regression on 5,000 historical leads (7 features, ROC-AUC 0.73, top-10% lift 2.4x), with a model card and per-lead explanations. |
| **Demo console** | Health, the K01–K12 KYC benchmark, the advisor NLU benchmark, sample prompts and an order simulator. |

## Screenshots

| | | |
|---|---|---|
| Landing<br>![landing](frontend/docs/screenshots/home-desktop.png) | Advisor<br>![advisor](frontend/docs/screenshots/advisor-desktop.png) | Quote<br>![quote](frontend/docs/screenshots/quote-desktop.png) |
| Advisor, Hindi (mobile)<br>![advisor hi](frontend/docs/screenshots/advisor-mobile-rec-hi.png) | KYC consent (mobile)<br>![consent](frontend/docs/screenshots/kyc-consent-mobile.png) | KYC approved, Hindi (mobile)<br>![k12](frontend/docs/screenshots/kyc-k12-hi-mobile.png) |
| KYC rejected (K01)<br>![k01](frontend/docs/screenshots/kyc-k01-desktop.png) | Expired bill (K11, mobile)<br>![k11](frontend/docs/screenshots/kyc-k11-mobile.png) | Order tracker<br>![track](frontend/docs/screenshots/track-desktop.png) |
| WhatsApp simulator<br>![wa](frontend/docs/screenshots/whatsapp-desktop.png) | Partner recovery queue<br>![partner](frontend/docs/screenshots/partner-desktop.png) | Demo console<br>![demo](frontend/docs/screenshots/demo-desktop.png) |

The full end-to-end journey in Hindi is in [`frontend/docs/screenshots/`](frontend/docs/screenshots/) (`e2e-*.png`).

## Architecture

![architecture](architecture/architecture.png)

- [`architecture/`](architecture/): the diagram as SVG, plus a Mermaid version with the numbered flows
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): module contracts and the HTTP API
- [`docs/ADVISOR_RULES.md`](docs/ADVISOR_RULES.md): eligibility and pricing rules
- [`docs/KYC_GROUND_TRUTH.md`](docs/KYC_GROUND_TRUTH.md): KYC test applicants and expected decisions
- [`docs/nlu/`](docs/nlu/README.md): the on-host NLU model, its benchmark and model card

**Stack:** FastAPI (Python 3.12), SQLite, Tesseract OCR, scikit-learn, ONNX Runtime; Next.js 14 static export with Tailwind; one Docker image serves both the API and the frontend.

## Getting started

Requirements: Python 3.12, Node 22, [uv](https://docs.astral.sh/uv/), and Tesseract OCR with `eng` and `hin` language data.

```bash
make setup     # backend venv + frontend dependencies
make api       # API on http://localhost:8000 (Swagger at /api/docs)
make web       # frontend on http://localhost:3000
```

Or with Docker (API and frontend together on port 8000):

```bash
docker compose up --build
```

The image runs in production mode and never accepts the public demo admin token. Set `UDYAM_ADMIN_TOKEN`, or read the generated one with `docker compose logs app | grep "Admin token"`.

### Configuration

Settings are read from environment variables or a `.env` file at the repo root (all prefixed `UDYAM_`, see [`backend/app/core/config.py`](backend/app/core/config.py)). The main switch is the advisor's language provider, `UDYAM_LLM_PROVIDER`:

| Value | What it uses |
|---|---|
| `local_nlu` | Fine-tuned multilingual encoder (INT8 ONNX, 71 MB) on the CPU. No network, no API key. Build it with `make nlu-setup nlu-dataset nlu-train` |
| `ollama` (default) | Local open model, e.g. `qwen2.5:3b` |
| `gemini` | Gemini Flash (`UDYAM_GEMINI_API_KEY`) |
| `anthropic` | Claude via the Anthropic API (`ANTHROPIC_API_KEY`) |
| `bedrock` | Claude via Amazon Bedrock |
| `none` | Deterministic templates only. Same bundles and prices |

If the provider is unavailable or returns invalid output, the advisor falls back to templates. `GET /api/v1/health` shows the active provider and OCR engine.

## Testing

```bash
make test            # backend test suite
make kyc-benchmark   # K01–K12 Smart KYC benchmark
make advisor-eval    # advisor NLU benchmark (145 labelled messages across 11 language variants)
make e2e             # real-browser journey test (needs the built frontend served on :8080)
cd frontend && npm run typecheck
```

Before recording a demo, stop the API and run `make reset-demo` to wipe the database and uploads and seed the partner demo journeys.

## Project structure

```
backend/app/       core | catalogue | quote | advisor | kyc | orders | whatsapp | partner | ml | system
backend/tests/     pytest suites and fixtures
backend/scripts/   KYC benchmark, model training, NLU dataset / training / evaluation
frontend/          Next.js app: customer journey, partner portal, demo console
data/              synthetic dataset, KYC specimen images, ground-truth JSON
docs/              case study, architecture, advisor rules, KYC ground truth, NLU
architecture/      solution architecture diagram
```

## Data

- Everything is synthetic: businesses, people, GSTIN and Udyam numbers and documents are fictional ([`data/DATASET_README.md`](data/DATASET_README.md)).
- 25 products, 5,000 leads (Apr–Jun 2026), mock GSTIN (3,534) and Udyam (2,723) registries, 47 KYC specimen images.
- All business rules (KYC recency, quote validity, ETAs) use a fixed reference date, **2026-07-15** ([`backend/app/core/clock.py`](backend/app/core/clock.py)), so results are reproducible.

## Design principles

1. **Deterministic core, generative surface.** Eligibility, recommendations, pricing, KYC decisions and SLA dates are plain, tested Python. The language model only extracts details from free text; the template path produces the same facts.
2. **Privacy by design (DPDP Act 2023).** Consent before any document is read; purpose limited to telecom KYC; images processed in memory; encrypted copies kept only for manual review and purged after 30 days; masked IDs in responses and logs; withdrawal erases data; documents never go to a language model.
3. **One journey ID** links advisor, quote, KYC, order and activation, which powers the tracker, funnel analytics and partner triage.
4. **Channels support partners, not replace them.** Referral links, attribution and a ranked recovery queue send leads the digital journey could not close back to the field force.
