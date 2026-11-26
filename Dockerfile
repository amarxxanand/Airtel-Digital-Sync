# syntax=docker/dockerfile:1.7
# Udyam Digital: single image serving the FastAPI API and the Next.js static export.
#   docker build -t udyam-digital .
#   docker run -p 8000:8000 -e UDYAM_LLM_PROVIDER=none udyam-digital
# On-host NLU: run `make nlu-train` first, then build; run with -e UDYAM_LLM_PROVIDER=local_nlu.

# ---------- 1) Frontend: Next.js static export -> /web/out ----------
FROM node:22-bookworm-slim AS web
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Empty base => the browser calls the API on the same origin.
ENV NEXT_PUBLIC_API_BASE=""
RUN npm run build

# ---------- 2) Runtime: Python 3.12 + Tesseract ----------
FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin \
      libglib2.0-0 libgomp1 fonts-dejavu-core curl tini \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY backend/app ./app
COPY backend/scripts ./scripts
COPY data /app/data
# On-host NLU artifacts (make nlu-train). The README is always present, so the glob COPY never fails and
# a build without a model still works (local_nlu then reports llm.available=false; see backend/models/README.md).
# The [r] in va[r] makes the path a glob, so the COPY also works when backend/var (or the model folder) does not exist.
COPY backend/models/README.md backend/va[r]/ml/nlu_onnx/model.onnx* backend/va[r]/ml/nlu_onnx/tokenizer.json* backend/va[r]/ml/nlu_onnx/nlu_model_card.json* /app/models/nlu_onnx/
COPY --from=web /web/out /app/frontend_dist

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin udyam \
 && mkdir -p /var/lib/udyam \
 && chown -R udyam:udyam /var/lib/udyam

ENV UDYAM_ENV=prod \
    UDYAM_DATA_DIR=/app/data \
    UDYAM_VAR_DIR=/var/lib/udyam \
    UDYAM_FRONTEND_DIST=/app/frontend_dist \
    UDYAM_LLM_PROVIDER=none \
    UDYAM_LOCAL_NLU_DIR=/app/models/nlu_onnx

USER udyam
VOLUME ["/var/lib/udyam"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--"]
# One worker: SQLite + in-process caches; sync routes run in the threadpool and
# Tesseract runs as a subprocess, so OCR requests still execute concurrently.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
