# Project Structure

## Root

### `run_pipeline.py`
- Backend orchestrator.
- Defines `PipelineRunResult` and `PipelineSummary`.
- Executes ingest, parse, proxy load, match, exception handling, and compatibility payload generation.

### `README.md`
- Minimal setup and launch instructions.
- High-level scaffold description only.

### `requirements.txt`
- Python dependencies for the pipeline, Oracle access, PDF parsing, Excel export, and Streamlit.

### `plan.txt`
- Project planning notes.
- Not part of the runtime pipeline.

## `app/`

### `app/streamlit_app.py`
- Frontend for uploading a PDF, running the pipeline, inspecting parsed rows and matches, reviewing exceptions, previewing payloads, and downloading the Excel export.
- Stores pipeline result and review decisions in session state.

## `pipeline/`

### `pipeline/ingest.py`
- Reads style rows from a PDF.
- Filters out headers and non-style rows.
- Prepares basic source-row records before parsing.

### `pipeline/parser.py`
- Normalizes descriptions.
- Expands abbreviations.
- Extracts structured attributes and retrieval fields.
- Enriches `ParsedSourceRow` objects.

### `pipeline/proxy_loader.py`
- Connects to Oracle.
- Reads proxy master and detail tables.
- Resolves usable columns dynamically.
- Converts DB rows into parsed `ProxyItem` models.

### `pipeline/candidate_retriever.py`
- Builds in-memory retrieval indexes for proxy items.
- Retrieves a reduced candidate subset using family signatures, structured fields, and identity keys.

### `pipeline/matcher.py`
- Implements deterministic matching.
- Performs exact matching, direct clustered scoring, fallback retrieval, ranking, and final status assignment.

### `pipeline/llm_rerank.py`
- Placeholder rerank layer.
- Currently just sorts candidates by score and is not wired into the executed pipeline.

### `pipeline/exception_handler.py`
- Converts review-worthy or conflicted matches into `ExceptionRow` records.
- Adds failure-stage and retrieval diagnostics for the review UI.

### `pipeline/ro_builder.py`
- Builds RO payload outputs.
- Exports workbook-ready MST, DTL, and SUB tables to Excel or CSV.
- Also keeps the older compatibility payload model path.

## `models/`

### `models/source_models.py`
- Pydantic model for parsed source rows.
- Holds raw text, normalized attributes, tokens, family signature, and retrieval keys.

### `models/proxy_models.py`
- Pydantic model for parsed proxy items.
- Mirrors the source-row structure so matching can compare like to like.

### `models/match_models.py`
- Pydantic models for `MatchCandidate`, `MatchResult`, and `ReviewedMatch`.
- Defines the match and review contract shared by backend and frontend.

## `config/`

### `config/normalization_rules.json`
- Parser replacement rules used during abbreviation expansion.

### `config/scoring_rules.json`
- Configurable weights and penalties used by the matcher.

### `config/thresholds.json`
- Confidence thresholds for auto-accept behavior.
- Also contains `review` and `reject` values that are not currently consumed by the matcher.

## `db/`

### `db/oracle_connection.py`
- Environment-driven Oracle connection helper.
- Supports DSN construction, optional thick mode initialization, and safe fallback when config is missing.

## `utils/`

### `utils/logger.py`
- Simple stdout logger factory used across the project.

### `utils/decorators.py`
- Logging and timing decorators for pipeline steps.

## `tests/`

### `tests/test_mapping_cache.py`
- Unit tests for mapped-data cache validation and cache-first matcher behavior.

### `tests/test_exception_handler_conflicts.py`
- Unit tests for exception-row conflict classification behavior.

### `tests/__init__.py`
- Package marker for the test module.
