# Pipeline Flow

## Full backend run (`run_pipeline.run`)

### 1) Ingest source data

- `pipeline.ingest.ingest_source_data(file_path)`:
  - with `file_path`: parses PDF page index `1` (page 2)
  - without `file_path`: returns one synthetic placeholder row
- `load_pdf()` uses `DynamicPDFTableParser` to produce:
  - row records (`row_id`, `dept_id`, `raw_description`)
  - numeric fields (`period_amounts`, `period_amount_records`, `row_total`)
  - layout metadata (`source_y`, `source_top`, `source_bottom`)
  - row validation flags
- Document-level metadata is attached to dataframe attributes as `source_document`.

### 2) Parse source records

- `pipeline.parser.parse_source_records(frame)` runs:
  - `filter_style_rows()`
  - `prepare_source_rows()`
  - `parse_rows()`
- Rows are kept only if they pass style gate (`\d+(PK|PP|PPK)`).
- Output: list of enriched `ParsedSourceRow`.

### 3) Load proxy catalog

- `pipeline.proxy_loader.load_proxy_items()`:
  - opens Oracle connection (if configured)
  - resolves usable column names for ID/code/description/join fields
  - fetches master/detail rows
  - parses each proxy description with `parse_description()`
- Returns parsed `ProxyItem` list (or empty list when DB unavailable).

### 4) Match rows (deterministic, stage-based)

`pipeline.matcher.match_rows(source_rows, proxy_items)` executes per source row:

1. Cache stage:
  - normalize source `raw_description`
  - lookup in `data/mapped_data.json`
  - if hit, resolve mapped `proxy_code` in loaded proxy records and return `cache_match`
2. Exact stage:
  - canonical string equality (`exact_match`)
3. Direct stage:
  - `cluster_filter` by `pack_size`, `segment`, `length_category`
  - score/rank candidates
  - autoselect via:
    - high-score rule
    - gap rule
    - single-candidate rule
4. Family stage:
  - build/reuse candidate index
  - retrieve focused subset
  - score/rank retrieved candidates
  - apply same autoselect rules
5. Review fallback:
  - `status="review"` with top candidate (or none) when no autoselect condition passes

Then, for matched rows only, plan-attribute enrichment is applied (`GEN_ID/NDL_ID/PRODCATG_ID`).

### 5) Build exception rows

- `pipeline.exception_handler.handle_exception_rows()` includes:
  - all `review` rows
  - matched rows where selected candidate has conflicts
- Adds failure-stage classification and retrieval diagnostics.

### 6) Build compatibility payload list

- `pipeline.ro_builder.build_ro_payloads()` creates list of `ROPayload` for matched rows.
- This path is kept for backend compatibility.

## Parse-only run (`run_pipeline.run_parse_only`)

Stages executed:

1. ingest
2. parse

Skipped:

- proxy loading
- matching
- exception handling
- payload build

## Streamlit run flow

### Upload page

- Supports two modes:
  - `Single PDF` (one file uploader)
  - `Multiple PDFs` (multi-file uploader)
- Stores uploaded PDF file(s) as temporary files.
- User can run:
  - Parse Only
  - Full Pipeline
- For multiple files, each file runs through backend independently, then results are merged in session:
  - row IDs are namespaced per document to avoid collisions
  - document name lookup is stored for downstream export

### After backend result is stored

- Session state keeps:
  - `PipelineRunResult`
  - uploaded filenames list
  - row-to-document lookup (`row_id -> document_name`)
  - reviewed results map (`row_id -> ReviewedMatch`)
- System pre-populates reviewed map for auto-matched rows.

### Exception review

- Reviewer can:
  - approve one proposed candidate
  - override with any proxy
  - clear decision
- Review decisions remain in session only.

### Final export path

- RO page reads reviewed final matches.
- Builds and previews consolidated approved mappings dataframe (single sheet) with columns:
  - `Match Reason`, `Document Name`, `Department`, `Description`
  - `Proxy`, `Proxy Description`, `RG`, `GEN ID Gender`
  - `January` ... `December`
  - `Total` (computed as sum of monthly columns, not extracted)
- Download button exports consolidated file (`Approved Mappings` sheet).
- Also keeps RO payload export path:
  - calls `build_ro_payload(final_matches, source_rows, proxy_items)`
  - calls `export_ro_payload(...)` to in-memory Excel buffer
  - download button exports workbook (`MST`, `DTL`, `SUB` sheets)

## Thresholds currently in use

Loaded from `config/thresholds.json`:

- `high_score_autoselect_threshold = 0.85` (fallback default)
- `direct_accept_threshold = 0.84`
- `family_accept_threshold = 0.88`
- `single_candidate_min_score = 0.65`
- `gap_autoselect_min_score = 0.8`
- `gap_autoselect_min_gap = 0.08`

Present but unused in match branching:

- `review`
- `reject`

## Error model

- `run()` and `run_parse_only()` each wrap the entire stage chain in one `try/except`.
- On exception:
  - one `PipelineError` is captured
  - partial outputs are returned
  - summary is still generated from available stage data
