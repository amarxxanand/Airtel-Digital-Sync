# backend/models

This folder exists so the Docker build always has one file to copy into
`/app/models/nlu_onnx` (see the `COPY` in `Dockerfile`). It holds no model.

The on-host NLU (`UDYAM_LLM_PROVIDER=local_nlu`) needs three artifacts, produced by
`make nlu-train` in `backend/var/ml/nlu_onnx/`:

- `model.onnx` (INT8 ONNX encoder)
- `tokenizer.json`
- `nlu_model_card.json`

`.dockerignore` re-includes exactly those three files, and the Dockerfile copies them to
`/app/models/nlu_onnx` (`UDYAM_LOCAL_NLU_DIR`). Build the image after training and they are
baked in. Build without them and the image still works: `local_nlu` reports
`llm.available=false` in `/api/v1/health` and the advisor behaves like provider `none`.

To use a model trained elsewhere, place the three files in `backend/var/ml/nlu_onnx/` and
run `docker build` (or `infra/aws/udyam-aws.sh release`). The image never installs torch or
`requirements-train.txt`.
