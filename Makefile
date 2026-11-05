# Udyam Digital: developer shortcuts
PY := backend/.venv/bin/python

.PHONY: setup api web test kyc-benchmark train build-web docker-up docker-prod reset-demo e2e

setup:            ## create venv + install backend and frontend deps
	cd backend && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
	cd frontend && npm install

api:              ## run the API with reload on :8000 (docs at /api/docs)
	cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000

web:              ## run the Next.js dev server on :3000
	cd frontend && npm run dev

test:             ## backend test suite
	cd backend && .venv/bin/python -m pytest

kyc-benchmark:    ## run the K01-K12 Smart KYC benchmark
	cd backend && .venv/bin/python -m scripts.run_kyc_benchmark

train:            ## (re)train the lead propensity model
	cd backend && .venv/bin/python -m app.ml.train

reset-demo:       ## wipe backend/var/udyam.db + uploads, re-init and seed partner demo journeys (restart the API after)
	cd backend && .venv/bin/python -m scripts.reset_demo --yes

e2e:              ## real-browser journey (needs the API serving frontend/out on :8080, see frontend/e2e/journey.mjs)
	cd frontend && npm run e2e

build-web:        ## static export of the frontend to frontend/out
	cd frontend && npm run build

docker-up:        ## local stack via docker compose
	docker compose up --build

docker-prod:      ## production stack (API + static frontend + Caddy TLS)
	docker compose -f docker-compose.prod.yml up -d --build
