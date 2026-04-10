# Proxy Mapping Processing Service

This repository is trimmed for server deployment of the FastAPI processing service.

## What this repository now contains

- FastAPI API service layer:
  - `api_service/main.py`
  - `api_service/routes/v1.py`
  - `api_service/service.py`
  - `api_service/mapper.py`
  - `api_service/schemas.py`
- Core pipeline modules used by API runtime:
  - `run_pipeline.py`
  - `pipeline/` (ingest, parser, matcher, exception handling, payload builder, parsing package)
  - `models/`, `db/`, `utils/`
- Runtime config and data assets:
  - `config/normalization_rules.json`
  - `config/scoring_rules.json`
  - `config/thresholds.json`
  - `data/mapped_data.json`
- Tests for API and pipeline behavior:
  - `tests/`

## Documentation

Detailed docs are in [`docs/`](./docs/README.md):

- [`docs/API.md`](./docs/API.md): endpoint contracts, auth, payloads, and error codes.
- [`docs/SERVICE.md`](./docs/SERVICE.md): internal module architecture and pipeline behavior.
- [`docs/CONFIGURATION.md`](./docs/CONFIGURATION.md): environment variables, runtime config files, and cache schema.

## What was intentionally excluded from deployment scope

Non-runtime and development-only assets were moved under `archive/`:

- `archive/dev_only/streamlit_app.py` (legacy Streamlit UI)
- `archive/dev_only/pipeline/llm_rerank.py` (placeholder/experimental module)
- `archive/dev_only/sample_inputs/` (extra sample PDFs)
- `archive/docs_legacy/` (legacy deep-dive documentation)

Removed scratch/local artifacts:

- `plan.txt`
- `pdfplumber_raw.txt`

## Runtime entrypoint

FastAPI app entrypoint:

- `api_service.main:app`

Main API endpoints:

- `GET /v1/health`
- `POST /v1/process`
- `POST /v1/process-folder`

`/v1/process` and `/v1/process-folder` require:

- `Authorization: Bearer ${API_BEARER_TOKEN}`

`POST /v1/process` supports two input modes:

- `multipart/form-data` with field `file` (PDF upload, n8n-friendly)
- `application/json` with `{"file_path":"<absolute_path>","mode":"full|parse_only"}` (legacy)

## Where main pipeline logic lives

- `run_pipeline.py` orchestrates parse-only and full pipeline runs.
- `pipeline/` contains ingest, parsing, matching, exception handling, proxy loading, and RO payload construction logic used by the API.

## Run API locally

Use one port value consistently for startup and requests.
Example: if you start on `8001`, use `http://127.0.0.1:8001/...` in every curl/docs URL.

Linux/macOS (bash):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export API_BEARER_TOKEN="change-me"
export API_HOST="0.0.0.0"
export API_PORT="8001"
uvicorn api_service.main:app --host "${API_HOST}" --port "${API_PORT}"
```

Windows (PowerShell):

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:API_BEARER_TOKEN="change-me"
$env:API_HOST="0.0.0.0"
$env:API_PORT="8001"
uvicorn api_service.main:app --host $env:API_HOST --port $env:API_PORT
```

Open Swagger UI:

- `http://127.0.0.1:${API_PORT}/docs`

Deployment-focused startup and preflight instructions are in `DEPLOYMENT.md`.

## Run tests

Run full test suite:

```bash
python -m unittest
```

Run API tests only:

```bash
python -m unittest tests.test_api_service
```
