# Mapping Service

Standalone FastAPI microservice for proxy description mapping.

## Scope

This repository now contains only mapping-service runtime code:

- API layer: `api_service/main.py`, `api_service/routes/v1.py`, `api_service/schemas.py`
- Mapping core: `mapping_core/service.py`
- Mapping logic (preserved as-is):
  - `pipeline/parser.py`
  - `pipeline/matcher.py`
  - `pipeline/candidate_retriever.py`
  - `pipeline/mapping_cache.py`
  - `pipeline/proxy_loader.py`
- Shared models/config/db:
  - `models/`
  - `config/*.json`
  - `db/cache_repository.py`
  - `db/oracle_connection.py`

Removed from scope:

- PDF ingestion/parsing pipeline
- RO payload builder
- CSV enrichment subsystem
- legacy `/v1/process`, `/v1/process-folder`, `/enrich-csv`

## API Endpoints

- `GET /v1/health`
- `POST /v1/map`
- `POST /v1/map-batch`

## Run Locally

```powershell
cd c:\Users\Lenovo\Documents\proxy_mapping_pipeline
pip install -r requirements.txt
uvicorn api_service.main:app --host 127.0.0.1 --port 8000 --reload
```

Swagger UI:

- `http://127.0.0.1:8000/docs`

## Quick Smoke Test (PowerShell)

```powershell
$base = "http://127.0.0.1:8000"

Invoke-RestMethod -Method Get -Uri "$base/v1/health"

Invoke-RestMethod -Method Post -Uri "$base/v1/map" -ContentType "application/json" -Body (@{
  description = "MENS 3PK CREW SOCKS BLACK"
} | ConvertTo-Json)

Invoke-RestMethod -Method Post -Uri "$base/v1/map-batch" -ContentType "application/json" -Body (@{
  rows = @(
    @{ id = "row_1"; description = "MENS 3PK CREW SOCKS BLACK" },
    @{ id = "row_2"; description = "MENS 3PK ANKLE SOCKS WHITE" }
  )
} | ConvertTo-Json -Depth 10)
```

## Batch Test Input (PowerShell)

```powershell
cd c:\Users\Lenovo\Documents\proxy_mapping_pipeline
pip install -r requirements.txt
uvicorn api_service.main:app --host 127.0.0.1 --port 8000 --reload
$base = "http://127.0.0.1:8000"

# 1) Health
Invoke-RestMethod -Method Get -Uri "$base/v1/health"
$base = "http://127.0.0.1:8000"
$rows = @(
  "BS 5PK SPORT TERRY ANKLE WHITE",
  "5PK TERRY TRAINER LINER BLACK",
  "5PK TERRY TRAINER LINER WHITE",
  "5PK CREW BLACK",
  "5PK CREW WHITE",
  "7PK BLACK TRAINER",
  "7PK WHITE TRAINER",
  "BS 5PK SPORT TERRY ANKLE WHITE",
  "BS 5PK SPORT TERRY AS STRIPE",
  "5PK TERRY TRAINER LINERS BLACK",
  "5PK TERRY TRAINER LINERS WHITE",
  "7PK TRAINER BLACK",
  "7PK TRAINER WHITE",
  "BS 5PK SPORT TERRY ANKLE BLACK",
  "BS 5PK SPORT TERRY ANKLE WHITE",
  "5PK CORE TRAINER SOCKS WHITE",
  "5PK CREW BLACK",
  "5PK CREW WHITE",
  "7PK TRAINER BLACK",
  "7PK TRAINER WHITE"
)

$body = @{
  rows = @()
}
for ($i=0; $i -lt $rows.Count; $i++) {
  $body.rows += @{ id = "row_$($i+1)"; description = $rows[$i] }
}

Invoke-RestMethod -Method Post -Uri "$base/v1/map-batch" -ContentType "application/json" -Body ($body | ConvertTo-Json -Depth 20)
```

## Response Notes

Each mapping response includes:

- `status` from matcher output (not recomputed)
- `best_match`
- `top_candidates` (top 3 ranked candidates with `proxy_id`, `proxy_code`, `proxy_description`, and `score`)
- `diagnostics`:
  - `parser` extracted structured attributes
  - `matching` decision/debug metadata
  - `proxy_cache` initialization metadata

## Tests

```powershell
python -m unittest discover -s tests -p "test_*.py"
```


# Docs Index

- [API Reference](./API.md)
- [Service Architecture](./SERVICE.md)
- [Configuration](./CONFIGURATION.md)

## Summary

This codebase is a standalone proxy mapping service.

Request flow:

1. API receives `/v1/map` or `/v1/map-batch`.
2. `mapping_core.service` normalizes input via `pipeline.parser.parse_description`.
3. Proxy catalog is loaded once and cached in memory.
4. Mapping cache is loaded from PostgreSQL once at startup and reused in memory.
5. `pipeline.matcher.match_rows` runs deterministic matching (direct -> cache override -> family).
6. API returns status, best match, top-3 candidates, and diagnostics.
