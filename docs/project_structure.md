# Project Structure

## Root files

### `run_pipeline.py`

- Backend orchestrator and CLI script entrypoint.
- Defines:
  - `PipelineRunResult`
  - `PipelineSummary`
- Exposes:
  - `run(file_path)` full pipeline
  - `run_parse_only(file_path)` ingest + parse only

### `README.md`

- Setup, runtime, and docs index.

### `requirements.txt`

- Runtime dependencies:
  - `streamlit`, `pydantic`, `pandas`
  - `python-dotenv`, `oracledb`
  - `pdfplumber`, `openpyxl`, `PyPDF2`

### `plan.txt`

- Project notes (non-runtime).

### `pdfplumber_raw.txt`

- Raw parser output artifact/reference (non-runtime module).

## `app/`

### `app/streamlit_app.py`

- Multi-page frontend:
  - Upload
  - Parsed Data
  - Matching Results
  - Exception
  - RO Payload
- Upload page supports `Single PDF` and `Multiple PDFs` modes.
- Runs backend functions and maintains review state in session.
- RO page exports:
  - consolidated approved mappings (single-sheet Excel)
  - RO payload workbook (`MST`, `DTL`, `SUB`).

## `pipeline/`

### `pipeline/ingest.py`

- Loads PDF page 2 via dynamic parser.
- Builds dataframe rows with period/date/layout metadata.
- Filters style rows and prepares `ParsedSourceRow`.

### `pipeline/parser.py`

- Description normalization, abbreviation expansion, token classification.
- Generates retrieval and family signatures.
- Entrypoint: `parse_source_records(frame)`.

### `pipeline/proxy_loader.py`

- Oracle reads for master/detail proxy tables.
- Dynamic schema-column resolution.
- Proxy parsing and process-local proxy cache.
- Downstream enrichment query (`get_proxy_plan_attributes`).

### `pipeline/mapping_cache.py`

- Strict validation and loading for `data/mapped_data.json`.
- Normalized PDF-description lookup map for cache-first matching.

### `pipeline/candidate_retriever.py`

- In-memory candidate index for family retrieval fallback.
- Multi-level retrieval strategy and diagnostics output.

### `pipeline/matcher.py`

- Deterministic stage-based matcher.
- Scoring, ranking, thresholds, decision diagnostics.
- Per-match enrichment of selected proxy plan attributes.

### `pipeline/exception_handler.py`

- Converts review/conflict outcomes to `ExceptionRow`.
- Failure-stage classification and retrieval diagnostics compaction.

### `pipeline/ro_builder.py`

- `build_ro_payloads()` compatibility payload list.
- `build_ro_payload()` dataframe tables for workbook export.
- `export_ro_payload()` local excel/csv writer.

### `pipeline/llm_rerank.py`

- Placeholder module; currently score sorting only.

### `pipeline/parsing/`

- `pdf_table_parser.py`:
  - dynamic `pdfplumber` layout parsing
- `header.py`:
  - period header detection, column boundary assignment, period date extraction
- `rows.py`:
  - row text/numeric parsing, descriptor-column logic, grand total parsing
- `geometry.py`:
  - row clustering helpers
- `validation.py`:
  - row and document total validation flags
- `date_utils.py`:
  - header token parser for period month metadata
- `constants.py`, `models.py`, `__init__.py`:
  - parser constants/dataclasses/exports

## `models/`

### `models/source_models.py`

- `ParsedSourceDocument`, `ParsedSourceRow`, `SourcePeriodAmount`, validation metadata models.

### `models/proxy_models.py`

- Parsed proxy row model aligned to source parsing outputs.

### `models/match_models.py`

- `MatchCandidate`, `MatchResult`, `ReviewedMatch`.
- `reviewed_match_from_result()` helper for review-state transitions.

## `config/`

### `config/normalization_rules.json`

- Abbreviation and token replacement rules for parser normalization.

### `config/scoring_rules.json`

- Matcher weights and penalty values.

### `config/thresholds.json`

- Autoselect thresholds for direct/family/high-score/gap/single-candidate decisions.

## `db/`

### `db/oracle_connection.py`

- Environment-driven Oracle connection factory.
- Optional thick-mode initialization.

## `utils/`

### `utils/logger.py`

- Shared stdout logger initializer.

### `utils/decorators.py`

- `@log_step` and `@time_execution`.

## `data/`

### `data/mapped_data.json`

- Hand-maintained mapping cache used as first stage of matching.

## `tests/`

### `tests/test_pdf_layout_parser.py`

- Validates dynamic parser behavior on real and synthetic layouts.

### `tests/test_mapping_cache.py`

- Cache validation and cache-first match-stage behavior.

### `tests/test_matcher_single_candidate_rules.py`

- Segment equivalence, single-candidate autoselect, gap rule behavior, BS/GS handling.

### `tests/test_exception_handler_conflicts.py`

- Exception behavior for selected vs non-selected candidate conflicts.

### `tests/test_proxy_plan_attributes.py`

- Plan-attribute reduction/enrichment query behavior.

### `tests/test_proxy_plan_enrichment.py`

- End-to-end enrichment integration in match results.

### `tests/test_ro_builder_enrichment.py`

- Payload field behavior for enrichment outputs.
