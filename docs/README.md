# Proxy Mapping Pipeline Docs

This folder contains code-level documentation for both the FastAPI layer and the internal matching pipeline.

## Document map

- [API Reference](./API.md): endpoints, auth, request/response contracts, and error codes.
- [Service Architecture](./SERVICE.md): internal modules, execution flow, and matching behavior.
- [Configuration](./CONFIGURATION.md): environment variables, JSON config files, and runtime data assets.
- [CSV Enrichment](./ENRICHMENT.md): standalone CSV->CSV enrichment flow, DB query path, allocation logic, diagnostics, and API/Streamlit entrypoints.

## System overview

The service has two entrypoints:

1. API runtime via `api_service.main:app`.
2. Direct pipeline execution via `run_pipeline.py`.

CSV enrichment has separate entrypoints:

1. API endpoint `POST /enrich-csv`.
2. CLI module `python -m proxy_enrichment.enrichment`.
3. Streamlit app `streamlit run proxy_enrichment/streamlit_enrichment_app.py`.

High-level flow:

1. Ingest one PDF (or all PDFs in a folder).
2. Parse source rows and normalize product attributes.
3. Load proxy catalog from Oracle.
4. Match source rows to proxies (cache + scoring + retrieval fallbacks).
5. Classify non-confident or conflicting rows as exceptions.
6. Build RO payload structures and map output to API responses.

## Endpoint test commands (PowerShell)

Use the full one-by-one command list in [../README.md](../README.md) under `API smoke tests (PowerShell)`.

Quick command map:

1. `GET /v1/health`
2. `POST /enrich-csv` (CSV upload)
3. `POST /v1/process` (unauthenticated check)
4. `POST /v1/process` multipart `parse_only`
5. `POST /v1/process` multipart `full`
6. `POST /v1/process` JSON path mode

## Core code paths

- API composition: `api_service/main.py`, `api_service/routes/v1.py`, `api_service/service.py`, `api_service/mapper.py`
- Pipeline orchestration: `run_pipeline.py`
- Pipeline stages: `pipeline/ingest.py`, `pipeline/parser.py`, `pipeline/proxy_loader.py`, `pipeline/matcher.py`, `pipeline/exception_handler.py`, `pipeline/ro_builder.py`
- Shared data models: `models/*.py`
- Oracle connectivity: `db/oracle_connection.py`
- Utilities: `utils/logger.py`, `utils/decorators.py`
