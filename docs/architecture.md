# Architecture

## Overview
`run_pipeline.run()` is the backend entry point. It executes a fixed sequence:

1. `pipeline.ingest.ingest_source_data`
2. `pipeline.parser.parse_source_records`
3. `pipeline.proxy_loader.load_proxy_items`
4. `pipeline.matcher.match_rows`
5. `pipeline.exception_handler.handle_exception_rows`
6. `pipeline.ro_builder.build_ro_payloads`

The Streamlit UI in `app/streamlit_app.py` wraps the same backend flow, stores the `PipelineRunResult` in session state, then adds a manual review step before producing an exportable RO payload workbook.

## High-Level Flow
```text
PDF upload
  -> temp file created by Streamlit
  -> ingest_source_data(file_path)
       -> load_pdf(page 2 only)
       -> pdfplumber extraction
       -> PyPDF2 fallback
       -> row_id / dept_id / raw_description dataframe
  -> parse_source_records(frame)
       -> filter_style_rows()
       -> prepare_source_rows()
       -> parse_rows()
       -> normalized attributes + family_signature + retrieval_keys
  -> load_proxy_items()
       -> Oracle master/detail read
       -> column resolution by candidate names
       -> parse_description() applied to every proxy description
  -> match_rows()
       -> exact_match
       -> direct cluster_filter + weighted scoring
       -> family candidate retrieval + weighted scoring
       -> matched or review
  -> handle_exception_rows()
       -> collect review rows
       -> also collect matched rows that still have conflicts
  -> Streamlit exception review
       -> approve top candidate
       -> or override with any proxy
  -> build_ro_payload() / export_ro_payload()
       -> local Excel workbook with MST / DTL / SUB sheets
```

## Layers

### Ingestion
- Implemented in `pipeline/ingest.py`.
- Reads only page 2 of the uploaded PDF.
- Prefers `pdfplumber` table extraction, falls back to word-position extraction, then falls back to text extraction.
- Produces a dataframe with `row_id`, `dept_id`, and `raw_description`.
- Removes obvious headers and metadata before the parser sees the rows.

### Parsing
- Implemented in `pipeline/parser.py`.
- Converts each source description into a normalized representation shared with proxy items.
- Extracts structured attributes used downstream:
  - `pack_size`
  - `color`
  - `segment`
  - `length_category`
  - `features`
  - `identity_tokens`
  - `variation_tokens`
  - `noise_tokens`
  - `family_signature`
  - `retrieval_keys`
- The same `parse_description()` function is reused for both source rows and proxy rows.

### Proxy Loading
- Implemented in `pipeline/proxy_loader.py`.
- Reads proxy data from Oracle tables `SMPL.FR_PXITEM_MST` and `SMPL.FR_PXITEM_DTL`.
- Detects usable column names dynamically from a list of candidates rather than assuming one schema spelling.
- Builds `ProxyItem` models after parsing the proxy description with the same parser used for source rows.
- Caches proxy items in-process so repeated runs in the same process can avoid reloading.

### Matching
- Implemented in `pipeline/matcher.py`.
- Deterministic multi-stage matcher:
  - exact canonical match
  - direct match over clustered proxies
  - family retrieval fallback using in-memory indexes
- Produces `MatchResult` objects with `status`, `decision_stage`, `selected_proxy`, `confidence`, `reason`, and ranked `top_candidates`.

### LLM Rerank
- `pipeline/llm_rerank.py` exists, but it is not part of the executed pipeline today.
- Its current implementation only sorts candidates by score; it does not call an LLM.
- There is no call to `rerank_matches()` from `run_pipeline.run()` or from the Streamlit app.
- In the current architecture this layer is a placeholder, not an active dependency.

### Exception Handling
- Implemented in `pipeline/exception_handler.py`.
- Converts low-confidence or conflicted match results into `ExceptionRow` objects.
- A row enters the exception list when:
  - the matcher returns `status="review"`, or
  - the matcher returns `status="matched"` but top candidates still contain conflicts
- Adds diagnostic fields such as `failure_stage`, `family_signature`, `identity_tokens`, `retrieval_path`, and compact retrieval diagnostics.

### Payload Builder
- Implemented in `pipeline/ro_builder.py`.
- There are two payload paths:
  - `build_ro_payloads()`: compatibility list of `ROPayload` models used by `run_pipeline.run()`
  - `build_ro_payload()`: table-shaped payload used by the Streamlit RO Payload page
- `build_ro_payload()` produces three worksheet-shaped dataframes:
  - `HOMS_ROENTRY_MST`
  - `HOMS_ROENTRY_DTL`
  - `HOMS_ROENTRY_SUB`
- `export_ro_payload()` exports those frames to Excel or CSV locally. No DB write occurs.

### Frontend
- Implemented in `app/streamlit_app.py`.
- Provides five pages:
  - Upload Page
  - Parsed Data Page
  - Matching Results Page
  - Exception Page
  - RO Payload Page
- Stores the latest `PipelineRunResult` and manual review decisions in Streamlit session state.
- Manual reviews are session-local; they are not persisted to a database or file automatically.

## Data Contracts
- `models/source_models.py`: normalized source row shape
- `models/proxy_models.py`: normalized proxy item shape
- `models/match_models.py`: candidate, match result, and reviewed match shapes

## Current Boundaries
- The system is read-only against Oracle.
- Matching is deterministic and explainable.
- Payload export is local-only.
- Manual review is part of the frontend flow, not the backend `run()` function.
