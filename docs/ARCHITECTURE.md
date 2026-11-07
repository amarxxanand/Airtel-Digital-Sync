# Udyam Digital: Architecture & Module Contracts

> Source of truth for module boundaries, shared contracts and the HTTP API.
> Build agents: read this fully before writing code. **Do not edit files you do
> not own** (ownership table below). Shared contracts are additive-only.

## 1. Design principles

1. **Deterministic core, generative surface.** Eligibility, recommendation,
   pricing, KYC decisions and SLA dates are pure, tested Python. The LLM only
   (a) extracts structured slots from free text in any language and (b) phrases
   explanations warmly in the user's language. If the LLM is down, slow, or
   returns something invalid, a template path produces the same facts. Judges
   run 15 live advisor scenarios, and a 3B local model must never pick an
   ineligible product.
2. **One journey ID threads everything:** advisor session → quote → KYC
   application → order → activation (`app/core/events.py`). Every module calls
   `track_event()` at its milestones; partner triage and funnel analytics read
   these events.
3. **Privacy by design (DPDP Act 2023):** consent before any document is
   ingested; purpose-limited notice in 10 languages; raw images processed
   in memory; only applications sent to manual review keep an encrypted copy
   (Fernet), purged after 30 days; identifiers masked in every API response that
   leaves the owner's own session and in all logs (`app/core/privacy.py`);
   consent withdrawal triggers erasure.
4. **Configurable LLM provider:** `UDYAM_LLM_PROVIDER = ollama | anthropic |
   bedrock | none`. Local dev: Ollama (`qwen2.5:3b` / `llama3.2:3b`) on the
   RTX 3060. AWS: Claude via Anthropic API or Amazon Bedrock (no GPU instance
   needed). `none`: deterministic templates, zero cost.
5. **Reference date / business clock:** every date rule and business date
   (KYC recency/expiry, quote validity, order date, ETAs, install slots) uses
   `app.core.clock.business_today()` / `business_now()` (2026-07-15 by default,
   per dataset README), never `date.today()`. Audit timestamps stay real UTC.

## 2. Repository layout

```
backend/app/
  core/       config.py db.py data.py privacy.py events.py ids.py   (platform)
  schemas/    common.py (platform, frozen) commerce.py kyc.py leads.py orders.py
  system/     health, meta, journey lookup                          (platform)
  catalogue/  eligibility + recommendation engine                    (commerce)
  quote/      pricing, persistence, share link, PDF                  (commerce)
  advisor/    dialog state machine, NLU, NLG, i18n, llm providers    (advisor)
  whatsapp/   WhatsApp Business simulator backend                    (advisor)
  kyc/        OCR pipeline, parsers, validators, registries, consent (kyc)
  orders/     orders, milestones, SLA, tracker, notifications        (orders)
  ml/         propensity model train/infer/explain                   (ml-partner)
  partner/    partners, attribution, commissions, triage, dashboard  (ml-partner)
backend/tests/          pytest (each module: tests/test_<module>_*.py)
backend/scripts/        CLIs (kyc benchmark, train, seed demo)
frontend/               Next.js 14 static export (customer app + partner portal)
data/                   synthetic dataset + data/ground_truth/*
docs/                   this file, ADVISOR_RULES.md, KYC_GROUND_TRUTH.md
infra/                  docker, caddy, aws
deliverables/           architecture diagram, business case deck, privacy note, demo script
```

Module plug-in points (no edits to `main.py` needed):
- `app/<module>/router.py` exposes `router` (already wired).
- `app/<module>/models.py` ORM models on `app.core.db.Base` (already imported by `init_db`).
- optional `app/<module>/startup.py` with `on_startup()` / `on_shutdown()`.

## 3. Ownership

| Path | Owner |
|---|---|
| `app/core/*` (incl. `clock.py`), `app/schemas/common.py`, `app/system/*`, `app/main.py`, `tests/conftest.py`, `tests/test_platform.py`, `requirements*.txt` | platform (lead) |
| `app/catalogue/*`, `app/quote/*`, `app/schemas/commerce.py`, `tests/test_catalogue_*.py`, `tests/test_quote_*.py` | commerce |
| `app/advisor/*`, `app/whatsapp/*`, `tests/test_advisor_*.py`, `tests/test_whatsapp_*.py` | advisor |
| `app/kyc/*`, `app/schemas/kyc.py`, `scripts/run_kyc_benchmark.py`, `tests/test_kyc_*.py` | kyc |
| `app/orders/*`, `app/schemas/orders.py`, `tests/test_orders_*.py` | orders |
| `app/ml/*`, `app/partner/*`, `app/schemas/leads.py`, `scripts/train_model.py`, `tests/test_ml_*.py`, `tests/test_partner_*.py` | ml-partner |
| `frontend/*` | frontend |

New Python dependencies: install into `backend/.venv` with
`uv pip install --python backend/.venv/bin/python <pkg>` and **report** them;
the lead adds them to `requirements.txt` (avoids concurrent edits).

## 4. Cross-module contracts (Python)

| Function | Owner | Callers |
|---|---|---|
| `catalogue.service.check_eligibility(profile, cart) -> list[EligibilityIssue]` | commerce | quote, advisor |
| `catalogue.service.recommend(profile) -> Recommendation` | commerce | advisor, whatsapp |
| `quote.service.price_cart(profile, lines, contract_months=None, partner_code=None) -> QuoteOut` | commerce | advisor, whatsapp |
| `quote.service.create_quote(db, *, journey_id, profile, lines, contract_months=None, partner_code=None) -> QuoteOut` | commerce | advisor, whatsapp |
| `quote.service.get_quote(db, quote_id) -> QuoteOut \| None` | commerce | orders |
| `quote.service.accept_quote(db, quote_id) -> QuoteOut` | commerce | whatsapp |
| `quote.service.mark_quote_ordered(db, quote_id) -> None` | commerce | orders |
| `kyc.service.get_application_summary(db, application_id) -> KycSummary \| None` | kyc | orders, partner |
| `orders.service.create_order(db, *, quote_id, kyc_application_id, contact_phone=None, preferred_slot=None) -> OrderSummary` | orders | whatsapp |
| `orders.service.get_order_summary_by_token(db, token) -> OrderSummary \| None` | orders | whatsapp |
| `partner.service.record_attribution(db, *, partner_code, event, journey_id=None, ref_id=None, value_inr=0) -> None` | ml-partner | advisor, quote, orders |
| `partner.service.resolve_partner(code) -> dict \| None` | ml-partner | advisor |
| `ml.service.score_lead(features: LeadFeatures) -> LeadScore` | ml-partner | partner |
| `core.events.create_journey / track_event / update_journey / get_journey` | platform | all |

Shared Pydantic contracts live in `app/schemas/` (see each file's ownership note).
Stubs exist for every contract so modules import cleanly from day one.

## 5. HTTP API (all JSON, prefix `/api/v1`)

### system (platform)
- `GET /health`: status, LLM provider status, OCR engine, ML model status
- `GET /meta`: languages, segments, reference date, journey stages
- `GET /journeys/{journey_id}`: journey state + events (masked)

### catalogue (commerce)
- `GET /catalogue/products`: all 25 products (+ eligibility metadata)
- `GET /catalogue/products/{product_id}`
- `GET /catalogue/cities`: known cities with tier + state (autocomplete)
- `POST /catalogue/classify` `{business_type}` → `{segment, segment_label, confidence}`
- `POST /catalogue/eligibility` `{profile, cart}` → `{valid, issues[]}`
- `POST /catalogue/recommend` `{profile}` → `Recommendation`

### quotes (commerce)
- `POST /quotes/preview` `{profile, lines[], contract_months?}` → `QuoteOut` (not saved; live repricing for toggles)
- `POST /quotes` `{journey_id?, profile, lines[], contract_months?, partner_code?}` → `QuoteOut`
- `GET /quotes/{quote_id}` → `QuoteOut`
- `PATCH /quotes/{quote_id}` `{lines?, contract_months?}` → `QuoteOut` (draft only)
- `POST /quotes/{quote_id}/accept` → `QuoteOut`
- `GET /quotes/shared/{share_token}` → `QuoteOut` (read-only shared link)
- `GET /quotes/{quote_id}/pdf` → `application/pdf` (1-page quote, GST breakdown, SLA terms, QR to share link)

### advisor (advisor)
- `GET /advisor/languages`
- `POST /advisor/sessions` `{language, channel?, partner_code?, assisted?, prefill_profile?}` → `AdvisorTurn`
- `POST /advisor/sessions/{session_id}/messages` `{text}` or `{quick_reply_id}` → `AdvisorTurn`
- `PATCH /advisor/sessions/{session_id}/profile` `{...BusinessProfile fields}` → `AdvisorTurn` (UI chips / direct edits)
- `GET /advisor/sessions/{session_id}` → `AdvisorTurn` (resume)
- `POST /advisor/explain` `{product_id, language}` → `{text}` (plain-language "what is X?")

`AdvisorTurn = {session_id, journey_id, language, state, messages[{role, text, kind}], quick_replies[{id,label}], profile, missing_slots[], recommendation?, done, llm_used}`

### kyc (kyc)
- `GET /kyc/consent/notice?lang=hi`: DPDP notice (versioned, purposes, retention, rights)
- `POST /kyc/applications` `{journey_id?, quote_id?, language, consent:{accepted:true, notice_version, purposes[]}}` → application (consent logged: timestamp, hashed IP/UA)
- `POST /kyc/applications/{id}/documents` multipart `doc_type, file` (PNG/JPG/PDF) → per-document extraction (fields masked for display, confidence, quality flags, detected type)
- `POST /kyc/applications/{id}/verify` → verification report: per-doc fields, registry results, checks matrix, anomalies, decision, remediation
- `GET /kyc/applications/{id}` → current state + report
- `POST /kyc/applications/{id}/withdraw-consent` → erases documents + extracted data, keeps a minimal audit record
- `GET /kyc/gstin-lookup/{gstin}` → `{found, status, legal_name, trade_name, constitution, address, state, registration_date, gstin_masked, format_valid, checksum_valid, suggestion?}`
- `GET /kyc/udyam-lookup/{udyam_no}` → `{found, enterprise_name, enterprise_type, major_activity, city, state, ...}`
- `GET /kyc/specimens` → K01–K12 specimen sets (demo)
- `POST /kyc/specimens/{applicant_id}/run` `{journey_id?, quote_id?}` → runs the full pipeline on specimen images (demo)
- `GET /kyc/benchmark` → K01–K12 expected vs actual decisions/anomalies (demo console)

### orders (orders)
- `POST /orders` `{quote_id, kyc_application_id, contact_phone?, preferred_slot?}` → `OrderSummary` + tracking link
- `GET /orders/track/{token}` → order, milestones[], ETA, engineer badge, install slot, notifications[]
- `GET /orders/track/{token}/slots` → reschedule options
- `POST /orders/track/{token}/reschedule` `{slot_id}`
- `POST /orders/{order_id}/advance` (header `X-Admin-Token`) → simulate next milestone (demo)
- `GET /orders/{order_id}/notifications` (header `X-Admin-Token`) → simulated SMS/WhatsApp payloads

### leads / ML (ml-partner)
- `POST /leads/propensity-score` `LeadFeatures` → `LeadScore`
- `POST /leads/propensity-score/batch`
- `GET /leads/model-card`: metrics, features, importances, thresholds
- `GET /leads/insights`: signals we found + KPIs (from data/ground_truth/leads_insights.json)
- `GET /leads/{lead_id}`: historical lead + score

### partner (ml-partner)
- `GET /partner/partners`, `GET /partner/partners/{code}`
- `GET /partner/dashboard?partner_code=`: KPIs, digital vs historical funnel, commissions
- `GET /partner/triage?partner_code=&segment=&city=&tier=&source=historical|live|all&limit=`: ranked recovery queue
- `POST /partner/triage/{item_id}/action` `{action: whatsapp|call|assist|snooze|won|lost, note?}`
- `GET /partner/referral-link?partner_code=`: URL + QR (SVG)
- `GET /partner/commissions?partner_code=`

### whatsapp simulator (advisor)
- `POST /whatsapp/inbound` `{wa_id, text? , reply_id?}` → `{messages:[WhatsApp-Cloud-API-like outbound payloads: text | interactive.button | interactive.list | document]}`
- `GET /whatsapp/conversations/{wa_id}`: history

## 6. Frontend routes (Next.js static export, `trailingSlash: true`)

`/` landing · `/advisor/` chat (+voice) · `/quote/?id=` builder · `/q/?t=` shared quote ·
`/kyc/?app=` consent+upload+verify · `/track/?t=` order tracker · `/partner/` dashboard ·
`/partner/triage/` · `/partner/lead/?id=` · `/whatsapp/` simulator · `/demo/` judge console ·
`/privacy/` DPDP notice.

API base: `NEXT_PUBLIC_API_BASE` (dev `http://localhost:8000`, prod same-origin `''`).

## 7. Running

```
cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000   # API + /api/docs
cd frontend && npm run dev                                         # http://localhost:3000
cd backend && .venv/bin/pytest                                     # tests
```
