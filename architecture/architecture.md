# Udyam Digital: solution architecture

Presentation diagram: [architecture.svg](architecture.svg) (vector) and [architecture.png](architecture.png) (2x raster).
This file carries the same design as a Mermaid diagram plus a legend and the five numbered flows.

```mermaid
flowchart LR
  subgraph CH["Client channels"]
    PWA["Mobile web PWA<br/>voice, camera, 10 languages"]
    WA["WhatsApp Business bot<br/>(Cloud API shapes, simulated)"]
    PP["Partner / field portal"]
    DC["Judge demo console"]
  end

  CF["CloudFront<br/>HTTPS / TLS, *.cloudfront.net<br/>origin: EC2 :80 via prefix list"]

  subgraph LLM["LLM back-ends (UDYAM_LLM_PROVIDER)"]
    OL["Ollama local<br/>qwen2.5:3b / llama3.2:3b"]
    BR["Claude on Amazon Bedrock<br/>IAM role, in AWS"]
    AN["Anthropic API<br/>key in SSM"]
  end

  subgraph EC2["EC2 t3.medium, Docker container (non-root), FastAPI + uvicorn, ap-south-1"]
    FE["Static Next.js 14 export"]
    CAT["Catalogue rules engine<br/>+ recommender"]
    ADV["Advisor dialog<br/>NLU / NLG, 10 languages"]
    GW["LLM provider gateway<br/>template fallback"]
    QT["Quote and PDF"]
    ML["ML propensity<br/>+ partner triage"]
    subgraph DPDP["DPDP boundary: personal data zone"]
      CON["Consent and privacy service"]
      KYC["Smart KYC pipeline<br/>preprocess, OCR Tesseract, parsers,<br/>validators, registry lookups,<br/>cross-checks, decision"]
      ORD["Orders, tracker<br/>+ notification simulator<br/>(WhatsApp Cloud API / DLT SMS)"]
      DB[("SQLite on encrypted EBS<br/>journeys, quotes, KYC masked + Fernet,<br/>orders, consent ledger, audit log")]
      DOC[("Encrypted manual-review doc store<br/>30-day purge")]
    end
  end

  subgraph REF["Read-only reference data (synthetic)"]
    GST[("GSTIN registry 3,534")]
    UDY[("Udyam registry 2,723")]
    PC[("Product catalogue 25")]
    LD[("Lead history 5,000")]
  end

  subgraph AWS["AWS controls"]
    SSM["SSM Parameter Store<br/>secrets"]
    IAM["IAM instance role<br/>least privilege"]
    IMDS["IMDSv2 required"]
    BUD["Budgets alarms 50/80/100%"]
  end

  PWA --> CF
  WA --> CF
  PP --> CF
  DC --> CF
  CF -->|"HTTP :80"| EC2
  ADV <--> CAT
  ADV --> GW
  GW -.-> OL
  GW -.-> BR
  GW -.-> AN
  CAT -->|"2 quote"| QT
  QT --> CON
  CON --> KYC
  KYC --> ORD
  KYC <--> DB
  KYC --> DOC
  KYC --> GST
  KYC --> UDY
  CAT --> PC
  ML --> LD
  EC2 -.-> SSM
  EC2 -.-> IAM
  EC2 -.-> IMDS
```

## Main data flows

| # | Flow | Path |
|---|---|---|
| 1 | Discovery | Owner chats or speaks (PWA or WhatsApp) -> Advisor extracts slots (LLM or template) -> rules engine recommends a bundle |
| 2 | Quote | Catalogue prices the cart with add-on toggles -> Quote service stores it, renders PDF, share link and QR |
| 3 | KYC | Consent notice and ledger -> upload -> pipeline -> GSTIN / Udyam registry lookups -> decision with remediation |
| 4 | Order / track | Approved KYC and accepted quote create an order -> milestones, SLA ETA, WhatsApp / SMS payloads -> tracker link |
| 5 | Partner triage | Drop-offs and leads scored by the propensity model -> partner queue (call, WhatsApp, assist) -> attribution |

## Legend

- Solid arrow: request or data flow. Dashed arrow: optional or external call (LLM back-ends, AWS control plane).
- Dashed rose outline: DPDP personal data zone (consent ledger, KYC data, orders, encrypted review store).
- Colours in the SVG: teal clients, blue core app, purple GenAI, green KYC and privacy, amber data, slate AWS controls.

## Key facts shown

- Deterministic core, generative surface: eligibility, pricing and KYC decisions are plain tested Python. The LLM only extracts slots and phrases text; any failure falls back to templates with the same facts.
- KYC documents are never sent to an LLM. Raw images stay in memory; only applications sent to manual review keep a Fernet-encrypted copy, purged after 30 days or on consent withdrawal.
- Only CloudFront can reach the instance (security group uses the CloudFront prefix list); no SSH, ops via SSM Session Manager; IMDSv2 required; secrets in SSM Parameter Store.
- Mock registries and datasets are synthetic: GSTIN 3,534, Udyam 2,723, catalogue 25 products, leads 5,000.
