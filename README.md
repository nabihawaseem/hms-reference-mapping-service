# Proxy Mapping Pipeline

Python pipeline for mapping style rows from a source PDF to proxy items loaded from Oracle, with deterministic matching, review handling, and local RO payload export.

## What the code does

- Parses page 2 of the uploaded PDF using a dynamic word-layout parser (`pdfplumber`).
- Cleans and normalizes style descriptions into structured merch attributes.
- Loads proxy master/detail rows from Oracle and parses proxy descriptions with the same rules.
- Matches source rows with a stage-based deterministic matcher:
  - cache match (`data/mapped_data.json`)
  - exact canonical match
  - direct scored match
  - family retrieval + scored match
  - review fallback
- Enriches matched rows with downstream plan attributes (`GEN_ID`, `NDL_ID`, `PRODCATG_ID`) via Oracle joins.
- Produces exception rows for review and supports two export paths in Streamlit:
  - consolidated approved mappings in one Excel sheet
  - RO payload tables (MST/DTL/SUB) for Excel or CSV export.

## Main entrypoints

- Backend full run: `run_pipeline.run(file_path)`
- Backend parse-only run: `run_pipeline.run_parse_only(file_path)`
- Frontend UI: `app/streamlit_app.py`
  - Upload page supports `Single PDF` and `Multiple PDFs` processing modes
- API app: `api_service.main:app`

## API (FastAPI v1)

The API layer is a thin wrapper around existing pipeline entrypoints. It handles:

- request validation
- filesystem path checks
- invoking existing pipeline modes
- response mapping
- request-level logging

Business logic remains in the pipeline modules.

### Endpoints

- `GET /v1/health`
- `POST /v1/process`
- `POST /v1/process-folder`

### `POST /v1/process` request

```json
{
  "file_path": "C:/path/to/input.pdf",
  "mode": "full"
}
```

Allowed `mode` values:

- `full`
- `parse_only`

### `POST /v1/process` response shape

- `status`
- `file_path`
- `mode`
- `summary`
- `approved_rows`
- `needs_approval_rows`
- `errors`

Classification behavior:

- `approved_rows` includes matches with decision stage:
  - `cache_match`
  - `direct_match`
  - `family_match`
- `needs_approval_rows` includes:
  - review/exception rows
  - ambiguous/non-approved outcomes
  - any row with exception context

Technical/pipeline-level captured errors are returned in `errors`.
Business-review outcomes are not API failures and still return HTTP 200.

### `POST /v1/process-folder` purpose

Batch-processes every PDF in a local folder in one request.

- Reuses the single-file service flow (`process_pipeline_request`) for each file.
- Keeps per-file isolation for business outcomes and technical failures.
- Runs sequentially in v1 by design (no unbounded concurrency).

### `POST /v1/process-folder` request

```json
{
  "input_folder": "C:/path/to/input_folder",
  "mode": "full"
}
```

Allowed `mode` values:

- `full`
- `parse_only`

### `POST /v1/process-folder` response shape

```json
{
  "status": "success",
  "input_folder": "C:/path/to/input_folder",
  "mode": "full",
  "total_files_found": 2,
  "total_files_processed": 2,
  "total_files_failed": 0,
  "summary": {
    "source_rows": 0,
    "proxy_items": 0,
    "matched_rows": 0,
    "review_rows": 0,
    "no_match_rows": 0,
    "exception_rows": 0,
    "ro_payloads": 0,
    "approved_rows": 0,
    "needs_approval_rows": 0
  },
  "files": [
    {
      "file_path": "C:/path/to/input_folder/file-a.pdf",
      "status": "success",
      "summary": {
        "source_rows": 0,
        "proxy_items": 0,
        "matched_rows": 0,
        "review_rows": 0,
        "no_match_rows": 0,
        "exception_rows": 0,
        "ro_payloads": 0,
        "approved_rows": 0,
        "needs_approval_rows": 0
      },
      "approved_rows": [],
      "needs_approval_rows": [],
      "errors": []
    }
  ]
}
```

Batch summary behavior:

- top-level `summary` is an aggregate of numeric summary fields across successfully processed files
- `files` preserves each file result independently
- `approved_rows` and `needs_approval_rows` are not merged across files

### API failure semantics

- Invalid input schema (including invalid mode): HTTP 422
- Empty/invalid file path format: HTTP 400
- Missing file: HTTP 404
- Non-PDF input: HTTP 400
- Unreadable file: HTTP 400
- Unexpected runtime failure: HTTP 500
- Empty/invalid `input_folder` format: HTTP 400
- Missing folder: HTTP 404
- Folder exists but contains no PDFs: HTTP 400
- Folder-level unexpected crash: HTTP 500
- Valid folder with mixed per-file results: HTTP 200 with `total_files_failed > 0`
- One bad PDF does not stop remaining files

For API-layer HTTP errors, response `detail` is structured:

```json
{
  "detail": {
    "error_code": "file_not_found",
    "message": "File not found.",
    "context": {
      "file_path": "C:/path/to/input.pdf"
    }
  }
}
```

### API local run and tests

From repository root:

```bash
pip install -r requirements.txt
uvicorn api_service.main:app --reload
```

Open:

- `http://127.0.0.1:8000/docs`

Run API tests:

```bash
python -m unittest tests.test_api_service
```

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run_pipeline.py
streamlit run app/streamlit_app.py
```

## Oracle configuration

`db/oracle_connection.py` reads environment variables (via `.env` + process env):

- `ORACLE_USER`
- `ORACLE_PASSWORD`
- Either:
  - `ORACLE_DSN`
  - or `ORACLE_HOST` + (`ORACLE_SERVICE` or `ORACLE_SID`) and optional `ORACLE_PORT`

Optional thick mode:

- `PYTHON_ORACLEDB_USE_THICK=true`
- `ORACLE_CLIENT_LIB_DIR=<instant_client_path>`

If Oracle config is missing, proxy loading returns an empty list and matching can only use the local cache path.

## Useful commands

- Run tests:
  - `python -m unittest`
- Run one module:
  - `python -m unittest tests.test_pdf_layout_parser`

## Docs map

- [docs/architecture.md](docs/architecture.md)
- [docs/project_structure.md](docs/project_structure.md)
- [docs/pipeline_flow.md](docs/pipeline_flow.md)
- [docs/parsing_logic.md](docs/parsing_logic.md)
- [docs/matching_logic.md](docs/matching_logic.md)
- [docs/exception_workflow.md](docs/exception_workflow.md)
- [docs/ro_payload.md](docs/ro_payload.md)
- [docs/decisions_and_tradeoffs.md](docs/decisions_and_tradeoffs.md)
