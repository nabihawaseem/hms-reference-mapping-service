# Architecture

## Runtime entrypoints

- `run_pipeline.run(file_path)`:
  - full backend path (ingest -> parse -> proxy load -> match -> exception -> compatibility payload build)
- `run_pipeline.run_parse_only(file_path)`:
  - ingest + parse only
- `app/streamlit_app.py`:
  - UI wrapper over backend paths plus human review and downloadable exports

Both backend entrypoints return a `PipelineRunResult` with stage outputs, summary counts, and captured errors.

## Backend sequence

`run_pipeline.run()` executes in this order:

1. `pipeline.ingest.ingest_source_data`
2. `pipeline.parser.parse_source_records`
3. `pipeline.proxy_loader.load_proxy_items`
4. `pipeline.matcher.match_rows`
5. `pipeline.exception_handler.handle_exception_rows`
6. `pipeline.ro_builder.build_ro_payloads` (compatibility payload list)

If any stage raises, `run()` captures one structured `PipelineError`, returns partial results accumulated so far, and does not continue remaining stages.

## High-level component map

```text
Source PDF
  -> DynamicPDFTableParser (page index 1 only)
  -> source dataframe + source_document metadata
  -> source row filtering + normalization
  -> ParsedSourceRow list
  -> load proxies from Oracle + parse same way as source
  -> deterministic matcher (cache/exact/direct/family/review)
  -> per-match plan-attribute enrichment
  -> exception row classification
  -> payload shaping (compatibility list and workbook-style frames)
```

## Core layers

### 1) Ingestion and layout parsing

- `pipeline/ingest.py` calls `DynamicPDFTableParser` (`pipeline/parsing/pdf_table_parser.py`) to parse page 2 (0-based index `1`).
- Output dataframe contains:
  - row identity and cleaned descriptor fields
  - period amount dicts + period amount records (with date metadata)
  - row/layout metadata (`row_total`, coordinates, validation flags)
- Dataframe `attrs["source_document"]` stores `ParsedSourceDocument` (period columns, grand totals, document validation).

### 2) Description parser

- `pipeline/parser.py::parse_description()` is used for:
  - source rows
  - proxy descriptions
- Extracts normalized fields:
  - structured attributes (`pack_size`, `color`, `segment`, `length_category`)
  - token families (`features`, `identity_tokens`, `variation_tokens`, `noise_tokens`)
  - retrieval fields (`family_signature`, `retrieval_keys`)

### 3) Proxy loading

- `pipeline/proxy_loader.py` reads:
  - `SMPL.FR_PXITEM_MST`
  - `SMPL.FR_PXITEM_DTL`
- Column names are discovered dynamically using candidate-name sets.
- Loader builds `ProxyItem` values and caches them in-process (`_PROXY_ITEMS_CACHE`).
- Additional helper:
  - `get_proxy_plan_attributes(pxitem_code)` resolves `GEN_ID/NDL_ID/PRODCATG_ID` via `VW_PLAN_DTL` join path.

### 4) Matching engine

- `pipeline/matcher.py` is deterministic and stage-based:
  - cache match using `data/mapped_data.json`
  - exact canonical match
  - direct filter+score
  - candidate retrieval + family score
  - review fallback
- Match outputs are `MatchResult` with:
  - status/decision
  - selected proxy
  - confidence and score gap
  - ranked `top_candidates`
  - enrichment fields and debug diagnostics

### 5) Exception workflow

- `pipeline/exception_handler.py` transforms non-clean outcomes into `ExceptionRow` values.
- Adds failure classification and retrieval diagnostics for review UX.

### 6) Payload layer

- `pipeline/ro_builder.py` has two outputs:
  - `build_ro_payloads()`: compatibility list (`ROPayload`) used by backend `run()`
  - `build_ro_payload()`: MST/DTL/SUB dataframe export path used by Streamlit
- `export_ro_payload()` writes locally:
  - Excel workbook
  - or CSV folder

No database write path exists in current code.

## Frontend architecture (Streamlit)

- `Upload Page`:
  - mode selector: `Single PDF` or `Multiple PDFs`
  - runs parse-only or full pipeline for selected file set
  - merges multi-file outputs into one in-session `PipelineRunResult` with document-scoped row IDs
- `Parsed Data Page`:
  - shows wide row view including period amount columns and grand total row
- `Matching Results Page`:
  - shows match summary and candidate detail
- `Exception Page`:
  - manual approve/override/clear flow
- `RO Payload Page`:
  - provides two export paths from reviewed final matches:
    - consolidated approved mappings single-sheet Excel export
    - RO payload workbook export (`MST`/`DTL`/`SUB`)

Session state keys:

- latest `PipelineRunResult`
- uploaded filename(s)
- row-to-document lookup (`row_id -> document_name`)
- reviewed result map (`row_id -> ReviewedMatch`)

## Caching layers

- Mapping cache:
  - `pipeline.mapping_cache.load_mapping_cache()` (`lru_cache`)
- Proxy item cache:
  - `pipeline.proxy_loader._PROXY_ITEMS_CACHE`
- Candidate index cache:
  - `pipeline.candidate_retriever._CACHED_INDEX`

Each cache has an explicit clear helper.

## Data contracts

- `models/source_models.py`:
  - `ParsedSourceDocument`, `ParsedSourceRow`, period/date metadata
- `models/proxy_models.py`:
  - parsed proxy representation aligned with source schema
- `models/match_models.py`:
  - `MatchCandidate`, `MatchResult`, `ReviewedMatch`

## Current boundaries

- Oracle access is read-only.
- Matching is deterministic and explainable.
- LLM rerank module is a placeholder and not part of the active execution path.
- Manual review decisions are session-local in Streamlit.
