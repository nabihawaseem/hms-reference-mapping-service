# API Reference

Base router: `/v1`  
Framework: FastAPI (`api_service/main.py`)

## Authentication

- `GET /v1/health` is public.
- `POST /v1/process` and `POST /v1/process-folder` require:
  - Header: `Authorization: Bearer <API_BEARER_TOKEN>`
- `POST /enrich-csv` is currently public (no bearer dependency wired).
- Auth failures return `401` with:
  - `detail.error_code = "unauthorized"`
  - `WWW-Authenticate: Bearer`

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/v1/health` | Liveness check |
| `POST` | `/v1/process` | Process one PDF (upload or server file path) |
| `POST` | `/v1/process-folder` | Process all `.pdf` files in a folder |
| `POST` | `/enrich-csv` | Enrich one uploaded CSV using Oracle-backed IL/PS enrichment |

---

## `GET /v1/health`

Response:

```json
{
  "status": "ok"
}
```

---

## `POST /v1/process`

`/process` supports two request modes.

### Mode A: `multipart/form-data` (n8n-friendly)

Fields:

- `file` (required): uploaded PDF
- `mode` (optional): `full` (default) or `parse_only`

Response model: `N8NProcessResponse`

```json
{
  "file_name": "sample.pdf",
  "matched_rows": [
    {
      "source_row": "5PK WHITE SPORT SOCKS",
      "proxy_code": "PX-001913",
      "proxy_description": "5PK WHITE SPORT SOCKS",
      "confidence": 0.97,
      "pair_pack": 5,
      "total_amount": 1200,
      "total_adj_amount": 500,
      "period_amount_records": []
    }
  ],
  "unmatched_rows": [],
  "error": null
}
```

### Mode B: `application/json` (server-local file path)

Body:

```json
{
  "file_path": "/absolute/path/to/file.pdf",
  "mode": "full"
}
```

Rules:

- `file_path` must be absolute.
- `file_path` must end with `.pdf`.
- `file_path` must be under:
  - `/data/project_files/PDS/Expriments/outlook-mail-service/downloads`
- file must exist, be a regular file, and be readable.

Response model: `ProcessResponse`

```json
{
  "status": "success",
  "file_path": "/resolved/path/file.pdf",
  "mode": "full",
  "summary": {
    "source_rows": 10,
    "proxy_items": 4000,
    "matched_rows": 7,
    "review_rows": 3,
    "no_match_rows": 0,
    "exception_rows": 3,
    "ro_payloads": 7,
    "approved_rows": 6,
    "needs_approval_rows": 4
  },
  "approved_rows": [],
  "needs_approval_rows": [],
  "errors": []
}
```

`mode` values:

- `full`: runs full matching pipeline.
- `parse_only`: ingestion + parsing only; matching outputs remain empty.

---

## `POST /v1/process-folder`

Body:

```json
{
  "input_folder": "/absolute/or/relative/folder",
  "mode": "full"
}
```

Behavior:

- scans only immediate files in `input_folder`
- includes only `.pdf` files (case-insensitive)
- processes files one by one and aggregates summary totals
- per-file failures are captured in `files[i].errors` instead of aborting the entire request

Response model: `ProcessFolderResponse`

```json
{
  "status": "success",
  "input_folder": "/resolved/folder/path",
  "mode": "full",
  "total_files_found": 3,
  "total_files_processed": 2,
  "total_files_failed": 1,
  "summary": {
    "source_rows": 20,
    "proxy_items": 8000,
    "matched_rows": 13,
    "review_rows": 7,
    "no_match_rows": 0,
    "exception_rows": 7,
    "ro_payloads": 13,
    "approved_rows": 11,
    "needs_approval_rows": 9
  },
  "files": []
}
```

---

## `POST /enrich-csv`

Content type:

- `multipart/form-data`
- required file field: `file`
- file extension must be `.csv` (case-insensitive)

Behavior:

1. Reads uploaded CSV into pandas.
2. Runs `proxy_enrichment.enrichment.enrich_dataframe(df)`.
3. Returns enriched rows in JSON along with summary counts.

Success response:

```json
{
  "status": "success",
  "input_rows": 123,
  "output_rows": 456,
  "skip_summary": {
    "proxy_not_found": 2,
    "missing_proxy_code": 1
  },
  "columns": [
    "proxy_code",
    "il_reference",
    "ps_code",
    "mapping_status",
    "qty",
    "loading_date"
  ],
  "rows": [
    {
      "proxy_code": "3732",
      "il_reference": "186-4446-04-R00-V00",
      "ps_code": null,
      "mapping_status": "IL_MAPPED_PS_MISSING",
      "qty": "10",
      "loading_date": "2026-06-21"
    }
  ]
}
```

Error behavior:

- `400` when uploaded file is not `.csv`:

```json
{
  "detail": "Only CSV files allowed"
}
```

- `500` for runtime failures:

```json
{
  "detail": "<exception message>"
}
```

---

## Error format

Most API validation/runtime errors use:

```json
{
  "detail": {
    "error_code": "invalid_file_path",
    "message": "file_path must be an absolute path.",
    "context": {
      "file_path": "tmp/sample.pdf"
    }
  }
}
```

Common `error_code` values:

- `unauthorized`
- `invalid_mode`
- `invalid_json_body`
- `missing_file`
- `missing_file_path`
- `invalid_file_path`
- `unsupported_file_type`
- `path_outside_allowed_directory`
- `file_not_found`
- `file_unreadable`
- `invalid_input_folder`
- `folder_not_found`
- `folder_unreadable`
- `no_pdf_files_found`
- `upload_persist_failed`
- `empty_upload`
- `pipeline_runtime_failure`
- `internal_service_error`

## Approval semantics in API response

Rows are considered `approved_rows` only when:

1. `status == "matched"`
2. no exception row exists for the same source row
3. `decision_stage` is one of:
   - `cache_match`
   - `direct_match`
   - `family_match`

All other outcomes are included in `needs_approval_rows`.
