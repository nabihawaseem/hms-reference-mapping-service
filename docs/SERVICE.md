# Service Architecture

This document describes how the internal pipeline works behind the API.

## Top-level execution modes

Implemented in `run_pipeline.py`:

- `run_parse_only(file_path)`
  - stages: ingest -> parse
- `run(file_path)`
  - stages: ingest -> parse -> load_proxy_items -> match_rows -> handle_exception_rows -> build_ro_payloads

Both modes return `PipelineRunResult` with:

- all stage outputs that completed
- `errors` list (captured as structured `PipelineError`)
- computed `summary`

The pipeline catches exceptions and returns partial state instead of raising.

## Module responsibilities

| Module | Responsibility |
| --- | --- |
| `pipeline/ingest.py` | PDF table extraction, style-row filtering, pair-pack/month adjustments, source row preparation |
| `pipeline/parsing/*` | Low-level word geometry, header/date parsing, row extraction, row/document validations |
| `pipeline/parser.py` | Description normalization and attribute extraction (pack, segment, color, features, family signature) |
| `pipeline/proxy_loader.py` | Oracle proxy catalog loading + proxy plan attribute enrichment lookup |
| `pipeline/matcher.py` | Cache lookup, candidate scoring/ranking, direct/family retrieval matching decisions |
| `pipeline/candidate_retriever.py` | Indexed retrieval fallbacks (family signature, structured fields, token keys) |
| `pipeline/exception_handler.py` | Collect manual-review rows and produce diagnostics |
| `pipeline/ro_builder.py` | Build RO payload dataframe sheets and compatibility payload models |
| `pipeline/mapping_cache.py` | Strict load/validate of `data/mapped_data.json` |
| `proxy_enrichment/enrichment.py` | Standalone CSV enrichment orchestrator (proxy -> IL allocation -> PS mapping) |
| `proxy_enrichment/db_access.py` | Oracle SQL queries and batched data fetch helpers for enrichment |
| `proxy_enrichment/allocation.py` | Color filtering, size fallback, allocation, and PS resolution helpers |
| `proxy_enrichment/common.py` | Shared normalization, typing, numeric helpers, and constants for enrichment |
| `api_service/routes/enrichment.py` | API endpoint `POST /enrich-csv` for CSV upload enrichment |

## Ingestion and PDF parsing

Source ingestion (`ingest_source_data`) behavior:

- with `file_path`: parse PDF page index `1` (second page)
- without `file_path`: return a single placeholder source row

Parsing internals:

1. `DynamicPDFTableParser` extracts words with `pdfplumber`.
2. Detects period columns and total column from header.
3. Resolves period date bands (WC/WE) and anchor year.
4. Parses row text + numeric amounts by column boundaries.
5. Validates row totals and document grand totals.
6. Returns `ParsedPage` with period metadata and validation flags.

After parsing:

- style rows are filtered (`filter_style_rows`) to remove headers/metadata
- row descriptions are cleaned
- `pair_pack` is extracted from description (`(\d+)PK`, default `1`)
- monthly adjusted values are computed: `month * pair_pack / 12`

## Description normalization and feature extraction

`pipeline/parser.py` applies deterministic rules:

- uppercase + whitespace normalization
- abbreviation expansion from `config/normalization_rules.json`
- extraction of:
  - `pack_size`
  - `color`
  - `segment`
  - `length_category`
  - feature tokens
  - identity/variation/noise token groups
  - `family_signature`
  - `retrieval_keys`

This output is stored on each `ParsedSourceRow`.

## Proxy loading and enrichment

`load_proxy_items()`:

- connects to Oracle via `db/oracle_connection.py`
- introspects master/detail schema dynamically
- chooses best available ID/code/description columns from candidate sets
- parses proxy descriptions with the same normalization logic as source rows
- caches proxy items in-process (`_PROXY_ITEMS_CACHE`)

Plan enrichment:

- `get_proxy_plan_attributes(pxitem_code)` joins:
  - `SMPL.FR_PXITEM_MST`
  - `SMPL.FR_PXITEM_DTL`
  - `SMPL.VW_PLAN_DTL`
- returns `gen_id`, `ndl_id`, `prodcatg_id`, plus all discovered IDs and enrichment status.

## Matching pipeline

`match_rows()` decision order per source row:

1. **Mapped-data cache match** (`data/mapped_data.json`)
2. **Exact canonical description match**
3. **Direct scoring pass** on cluster-filtered proxies
4. **Family retrieval pass** with indexed fallback retrieval + scoring
5. Mark for review when no confident auto-selection exists

Scoring (`compute_score`) combines:

- weighted structured attributes (pack, length, segment, color)
- feature matches
- strong identity token/phrase logic
- token overlap
- conflict penalties (family mismatches, proxy-only identity, thermal/support conflicts)

Auto-select rules:

- high-score threshold rule
- clear score-gap rule
- single-candidate/no-conflict rule

Thresholds come from `config/thresholds.json`.

## Candidate retrieval fallback levels

When direct pass is inconclusive:

1. `level1`: family signature exact posting list
2. `level2`: structured intersections/singletons (`pack_size`, `segment`, `length_category`)
3. `level3`: retrieval key + identity token index postings

Diagnostics include hit counts, selected path, and candidate count.

## Exception handling

`handle_exception_rows()` collects rows that are:

- `review`, `no_match`, or
- `matched` but with hard conflicts in selected/top candidates

It adds:

- `failure_stage` classification
- `diagnostic_summary`
- retrieval diagnostics snapshot

Special handling:

- proxy-only audience conflicts may be treated as soft for clear winners when source has no explicit segment.

## API mapping semantics

`api_service/mapper.py` transforms `PipelineRunResult` to API schemas:

- computes month and adjusted month values from period records where available
- attaches period record metadata to approved/review rows
- converts pipeline errors into API `ProcessError`

Approval in API output is stricter than `status="matched"`:

- only `cache_match`, `direct_match`, and `family_match` decision stages are auto-approved.

## RO payload generation

`pipeline/ro_builder.py` provides:

- `build_ro_payload(...)` -> table-shaped sheets:
  - `HOMS_ROENTRY_MST`
  - `HOMS_ROENTRY_DTL`
  - `HOMS_ROENTRY_SUB`
- `export_ro_payload(...)` -> Excel workbook or CSV folder
- `build_ro_payloads(...)` -> compatibility list of structured `ROPayload` objects

## Logging and observability

- Step start/end and execution time decorators in `utils/decorators.py`
- API logs include start/end/failure and duration per request
- Matching includes cache diagnostics and sample keys

## CSV Enrichment subsystem

`proxy_enrichment/enrichment.py::enrich_dataframe` runs a CSV->CSV enrichment path separate from the PDF matcher.

High-level stage order:

1. Validate required input columns (`proxy_code`, `qty`, `loading_date` aliases supported).
2. Batch fetch proxy IDs (`PXITEM_CODE -> TRANMST_PK`).
3. Batch fetch plan rows (including `SMPL_REF_NO`, `ART_ID`, `SIZE_ID`, `CLR_ID`, `CLR_DESC`, `NDL_ID`).
4. Batch fetch size master (`SIZE_ID -> SIZE_DESC`) and attach to plan rows.
5. Batch fetch PS candidate rows for relevant proxy IDs.
   - PS linkage key is `PXITEM_FK + NDL_ID` (not `ART_ID/SIZE_ID/CLR_ID`).
6. For each input row:
   - derive color hint from text fields
   - color-filter IL candidates via DB `CLR_DESC` (non-destructive fallback when no color match)
   - allocate qty by history hook (stub) or max-size fallback
   - run PS mapping after IL allocation
   - emit output rows preserving all input columns plus enriched `proxy_code`, `il_reference`, `ps_code`

Diagnostics persisted to dataframe attributes include:

- `skip_reason_counts`
- `pipeline_stage_debug`
- `pipeline_drop_counts`
- `allocation_debug_samples`
- `size_fallback_mode_counts`
- `ps_match_mode`
- `il_rows_with_ps`
- `il_rows_without_ps`
- `ps_rows_returned_total`

IL reference matching path for enrichment is relational:

1. `FR_PXITEM_MST.PXITEM_CODE = proxy_code` to resolve `TRANMST_PK`.
2. `FR_PXITEM_DTL.TRANMSTPK_FK = TRANMST_PK`.
3. `VW_PLAN_DTL.TRANDTL_PK = FR_PXITEM_DTL.TRANDTLPK_FK`.
4. `VW_PLAN_DTL.SMPL_REF_NO` is emitted as `il_reference`.
