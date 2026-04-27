# Deployment Guide

## Start Service

Linux/macOS:

```bash
export API_HOST="0.0.0.0"
export API_PORT="8000"
uvicorn api_service.main:app --host "${API_HOST}" --port "${API_PORT}"
```

Windows PowerShell:

```powershell
$env:API_HOST="0.0.0.0"
$env:API_PORT="8000"
uvicorn api_service.main:app --host $env:API_HOST --port $env:API_PORT
```

## Runtime Requirements

Required folders/files:

- `api_service/`
- `mapping_core/`
- `pipeline/parser.py`
- `pipeline/matcher.py`
- `pipeline/candidate_retriever.py`
- `pipeline/mapping_cache.py`
- `pipeline/proxy_loader.py`
- `db/cache_repository.py`
- `models/`, `db/`, `utils/`
- `config/`
- `requirements.txt`

## Health Check

```bash
curl -sS http://127.0.0.1:8000/v1/health
```

Expected:

```json
{"status":"ok"}
```

## Smoke Test

```bash
curl -sS -X POST http://127.0.0.1:8000/v1/map \
  -H "Content-Type: application/json" \
  -d '{"description":"MENS 3PK CREW SOCKS BLACK"}'
```

## Notes

- Service startup preloads proxy catalog once.
- Service startup preloads mapping cache from PostgreSQL once.
- If Oracle is unavailable, service still starts with empty proxy catalog.
- If PostgreSQL is unavailable, service still starts with empty mapping cache.
- No auth token is required for current endpoints.
