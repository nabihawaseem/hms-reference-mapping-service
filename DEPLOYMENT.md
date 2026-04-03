# Deployment Guide

## Uvicorn Startup

Exact command:

```bash
set -a; source .env; set +a
uvicorn api_service.main:app --host ${API_HOST} --port ${API_PORT}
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

```bash
curl -sS http://127.0.0.1:${API_PORT}/v1/health
```

Expected response:

```json
{"status":"ok"}
```

## Folder Endpoint Smoke Test

1. Ensure a server-local folder exists with one or more `.pdf` files.
2. Call:

```bash
curl -sS -X POST http://127.0.0.1:${API_PORT}/v1/process-folder \
  -H "Authorization: Bearer ${API_BEARER_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"input_folder":"/absolute/path/to/pdf_folder","mode":"full"}'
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
