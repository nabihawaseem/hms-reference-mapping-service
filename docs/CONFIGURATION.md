# Configuration Reference

## Environment variables

### API runtime (`api_service/config.py`)

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `API_BEARER_TOKEN` | Yes | None | Required at startup; app raises on missing value. |
| `API_HOST` | No | `127.0.0.1` | Host used by deployment scripts / uvicorn startup. |
| `API_PORT` | No | `8000` | Must parse as integer between `1` and `65535`. |

### Oracle connectivity (`db/oracle_connection.py`)

Any valid DSN strategy is supported:

1. Direct DSN:
   - `ORACLE_USER`
   - `ORACLE_PASSWORD`
   - `ORACLE_DSN`
2. Host/service construction:
   - `ORACLE_USER`
   - `ORACLE_PASSWORD`
   - `ORACLE_HOST`
   - `ORACLE_PORT` (optional, default `1521`)
   - `ORACLE_SERVICE` or `ORACLE_SID`

Optional thick-mode settings:

- `PYTHON_ORACLEDB_USE_THICK=true` to enable thick mode
- `ORACLE_CLIENT_LIB_DIR` for Oracle client libraries

If connection variables are incomplete (or `oracledb` is not installed), proxy loading and enrichment gracefully return empty/not-found behavior.

## JSON configuration files

### `config/normalization_rules.json`

Used by `pipeline/parser.py`:

- `replace_map`: token replacement dictionary applied during description normalization
- supports custom abbreviation normalization (for example `AS -> ANKLE`, `TL -> TRAINER LINER`)

### `config/scoring_rules.json`

Used by `pipeline/matcher.py`:

- attribute weights and penalties for candidate scoring
- includes soft-match ratios and proxy-only penalties

### `config/thresholds.json`

Used by `pipeline/matcher.py`:

- direct/family auto-select thresholds
- single-candidate minimum score
- gap auto-select minimum score and score-gap

## Mapping cache file

Path: `data/mapped_data.json`

Validated by `pipeline/mapping_cache.py` with strict structure:

- top-level keys must be exactly:
  - `customer_id`
  - `customer_name`
  - `generated_from`
  - `mappings`
- each mapping must be exactly:
  - `pdf_description`
  - `hms_description`
  - `proxy_code`

Additional validation:

- null/empty values are rejected
- duplicate `pdf_description` values after normalization are rejected
- malformed payload raises `MappingCacheValidationError`

Current repository snapshot metadata:

- `customer_id`: `186`
- `customer_name`: `PRIMARK`
- mappings count: `24`

## Runtime file dependencies

At minimum, deployed runtime should include:

- `api_service/`
- `pipeline/`
- `models/`
- `db/`
- `utils/`
- `config/`
- `data/`
- `run_pipeline.py`
- `requirements.txt`

## Local defaults and path rules

- JSON mode for `/v1/process` enforces absolute PDF path and restricts it to:
  - `/data/project_files/PDS/Expriments/outlook-mail-service/downloads`
- Folder mode validates folder existence/readability and processes `.pdf` files in that directory only (non-recursive).
