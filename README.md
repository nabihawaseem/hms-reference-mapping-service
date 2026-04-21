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

## API smoke tests (PowerShell)

Run these commands one by one in PowerShell from repo root (`c:\Users\Lenovo\Documents\proxy_mapping_pipeline`).

1. Resolve env from `.env` (including `API_BEARER_TOKEN`, Oracle vars, host/port if present):

```powershell
Get-Content .env | ForEach-Object {
  if ($_ -notmatch '^\s*#' -and $_ -match '=') {
    $parts = $_ -split '=', 2
    $name = $parts[0].Trim()
    $value = $parts[1].Trim().Trim('"').Trim("'")
    if ($name) { Set-Item -Path "Env:$name" -Value $value }
  }
}
if (-not $env:API_BEARER_TOKEN) { $env:API_BEARER_TOKEN = "nabiha123" }
if (-not $env:API_HOST) { $env:API_HOST = "127.0.0.1" }
if (-not $env:API_PORT) { $env:API_PORT = "8000" }
```

2. Start API server:

```powershell
.\venv\Scripts\python -m uvicorn api_service.main:app --host $env:API_HOST --port $env:API_PORT
```

3. In a new PowerShell terminal, prepare variables:

```powershell
$BASE = "http://127.0.0.1:$env:API_PORT"
$TOKEN = $env:API_BEARER_TOKEN
$PDF = (Resolve-Path "input\KEYLINES - AW26 SOCKS - INTERLOOP LIMITED.pdf").Path
$BODY = @{ file_path = $PDF; mode = "parse_only" } | ConvertTo-Json -Compress
```

4. `GET /v1/health`:

```powershell
curl.exe -s "$BASE/v1/health"
```

5. `POST /enrich-csv` (valid CSV upload):

```powershell
curl.exe -s -X POST "$BASE/enrich-csv" -F "file=@input\TRO-MRP\Proxy-approved-rows(in).csv;type=text/csv"
```

6. `POST /v1/process` without auth (expected `401`):

```powershell
curl.exe -s -X POST "$BASE/v1/process" -H "Content-Type: application/json" -d "$BODY"
```

7. `POST /v1/process` with auth (multipart, `parse_only`):

```powershell
curl.exe -s -X POST "$BASE/v1/process" -H "Authorization: Bearer $TOKEN" -F "file=@input\KEYLINES - AW26 SOCKS - INTERLOOP LIMITED.pdf;type=application/pdf" -F "mode=parse_only"
```

8. `POST /v1/process` with auth (multipart, `full`):

```powershell
curl.exe -s -X POST "$BASE/v1/process" -H "Authorization: Bearer $TOKEN" -F "file=@input\KEYLINES - AW26 SOCKS - INTERLOOP LIMITED.pdf;type=application/pdf" -F "mode=full"
```

9. `POST /v1/process` with auth (JSON path mode):

```powershell
curl.exe -s -X POST "$BASE/v1/process" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d "$BODY"
```

Note: JSON path mode is restricted to files under `/data/project_files/PDS/Expriments/outlook-mail-service/downloads`.

## Run tests

Run full test suite:

```bash
python -m unittest
```

Run API tests only:

```bash
python -m unittest tests.test_api_service
```
