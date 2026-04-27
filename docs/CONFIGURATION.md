# Configuration

## Environment Variables

### API Runtime

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `API_HOST` | No | `127.0.0.1` | Uvicorn host |
| `API_PORT` | No | `8000` | Uvicorn port |

### Oracle Connectivity (`db/oracle_connection.py`)

Supported options:

1. Direct DSN:
   - `ORACLE_USER`
   - `ORACLE_PASSWORD`
   - `ORACLE_DSN`
2. Host/service build:
   - `ORACLE_USER`
   - `ORACLE_PASSWORD`
   - `ORACLE_HOST`
   - `ORACLE_PORT` (optional, default `1521`)
   - `ORACLE_SERVICE` or `ORACLE_SID`

Optional thick mode:

- `PYTHON_ORACLEDB_USE_THICK=true`
- `ORACLE_CLIENT_LIB_DIR=<path>`

If Oracle is unavailable, proxy catalog initialization falls back to an empty list.

### PostgreSQL Cache Connectivity (`db/cache_repository.py`)

Required:

- `POSTGRES_HOST`
- `POSTGRES_PORT`
- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`

If PostgreSQL cache loading fails, mapping cache initialization falls back to an empty cache.

## JSON Config Files

- `config/normalization_rules.json` used by parser normalization.
- `config/scoring_rules.json` used by matcher scoring.
- `config/thresholds.json` used by matcher decision thresholds.

## Mapping Cache

- Source table: `public.primark_proxy`
- Loaded by `pipeline.mapping_cache` through `db/cache_repository.py`
- Loaded once at startup and stored in process memory for O(1) lookup
- Used in the matcher cache-match stage

## Runtime File Dependencies

Required:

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
