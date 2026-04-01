# API Service Layer

## Purpose

`api_service/` adds a thin FastAPI wrapper around the existing pipeline entrypoints in `run_pipeline.py`.

This layer is intentionally limited to:

- request validation
- file/path checks
- invoking existing pipeline modes
- mapping pipeline outputs into API response JSON
- lightweight request-level logging

Business logic remains in existing pipeline modules.

## Endpoints (v1)

- `GET /v1/health`
- `POST /v1/process`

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
`summary`, `approved_rows`, `needs_approval_rows`, and `errors` are always present in successful responses.

## Error handling

- Invalid input schema (including invalid mode): HTTP 422
- Empty/invalid file path format: HTTP 400
- Missing file: HTTP 404
- Non-PDF input: HTTP 400
- Unreadable file: HTTP 400
- Unexpected runtime failure: HTTP 500

For API-layer HTTP errors, response detail is structured:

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

Business-review outcomes are not HTTP errors and remain in `needs_approval_rows` with HTTP 200.

## Parse-only behavior

`parse_only` returns the same response envelope.

- `approved_rows = []`
- `needs_approval_rows = []`
- `summary` and `errors` remain meaningful

No business match results are fabricated.

## Local run

From repository root:

```bash
pip install -r requirements.txt
uvicorn api_service.main:app --reload
```

Then open:

- `http://127.0.0.1:8000/docs`

## Run tests

From repository root:

```bash
python -m unittest tests.test_api_service
```

## Small assumption

Pipeline output uses `MatchResult.decision_stage` values.

Per product requirement, only `cache_match`, `direct_match`, and `family_match` are treated as approved.
Any other decision stage (including `exact_match`) is classified into `needs_approval_rows` as a non-approved business outcome.
