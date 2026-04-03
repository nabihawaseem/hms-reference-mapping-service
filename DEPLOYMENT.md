# Deployment Guide

## Uvicorn Startup

Port rule:

- The API listens on the port passed to `uvicorn --port`.
- Use the same port in every request URL.
- Example: if startup uses port `8001`, call `http://127.0.0.1:8001/...`.

Linux/macOS (bash):

```bash
export API_BEARER_TOKEN="change-me"
export API_HOST="0.0.0.0"
export API_PORT="8001"
uvicorn api_service.main:app --host "${API_HOST}" --port "${API_PORT}"
```

Windows (PowerShell):

```powershell
$env:API_BEARER_TOKEN="change-me"
$env:API_HOST="0.0.0.0"
$env:API_PORT="8001"
uvicorn api_service.main:app --host $env:API_HOST --port $env:API_PORT
```

Expected working directory:

- Repository root (the directory containing `api_service/`, `pipeline/`, `config/`, and `data/`).

## Required Runtime Folders

These paths must exist in the deployed directory:

- `api_service/`
- `pipeline/`
- `models/`
- `db/`
- `utils/`
- `config/`
- `data/`

Required runtime files:

- `run_pipeline.py`
- `requirements.txt`
- `config/normalization_rules.json`
- `config/scoring_rules.json`
- `config/thresholds.json`
- `data/mapped_data.json`

## Health Check

Linux/macOS (bash):

```bash
curl -sS http://127.0.0.1:${API_PORT}/v1/health
```

Windows (PowerShell):

```powershell
curl.exe -sS "http://127.0.0.1:$env:API_PORT/v1/health"
```

Expected response:

```json
{"status":"ok"}
```

## Folder Endpoint Smoke Test

1. Ensure a server-local folder exists with one or more `.pdf` files.
2. Call:

Linux/macOS (bash):

```bash
curl -sS -X POST http://127.0.0.1:${API_PORT}/v1/process-folder \
  -H "Authorization: Bearer ${API_BEARER_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"input_folder":"/absolute/path/to/pdf_folder","mode":"full"}'
```

Windows (PowerShell):

```powershell
curl.exe -X POST "http://127.0.0.1:$env:API_PORT/v1/process-folder" `
  -H "Authorization: Bearer $env:API_BEARER_TOKEN" `
  -H "Content-Type: application/json" `
  -d "{\"input_folder\":\"C:/absolute/path/to/pdf_folder\",\"mode\":\"full\"}"
```

## Single-File Upload Smoke Test (n8n Contract)

Call `/v1/process` with multipart upload:

Linux/macOS (bash):

```bash
curl -sS -X POST http://127.0.0.1:${API_PORT}/v1/process \
  -H "Authorization: Bearer ${API_BEARER_TOKEN}" \
  -F "file=@/absolute/path/to/file.pdf"
```

Windows (PowerShell):

```powershell
curl.exe -X POST "http://127.0.0.1:$env:API_PORT/v1/process" `
  -H "Authorization: Bearer $env:API_BEARER_TOKEN" `
  -F "file=@C:/absolute/path/to/file.pdf"
```

## Preflight Checklist

Before first startup, verify:

- Python 3.10+ is installed.
- You are in the repository root.
- Virtual environment is active.
- `pip install -r requirements.txt` completed successfully.
- `config/*.json` files are present.
- `data/mapped_data.json` is present and readable.
- Runtime process user has read access to input PDF paths/folders.
- API security/runtime variables are set:
  - `API_BEARER_TOKEN`
  - `API_HOST` (default `127.0.0.1`)
  - `API_PORT` (default `8000`)
- If Oracle enrichment is required, environment variables are set:
  - `ORACLE_USER`
  - `ORACLE_PASSWORD`
  - `ORACLE_DSN` (or `ORACLE_HOST` + `ORACLE_SERVICE`/`ORACLE_SID`)

## Assumptions

- API runtime is invoked from repository root (or equivalent `WorkingDirectory` in systemd).
- Input files/folders passed to API are server-local filesystem paths.
- Oracle connectivity is optional for startup; if missing, proxy loading may return empty results.
