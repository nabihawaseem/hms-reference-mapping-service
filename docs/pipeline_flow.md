# Pipeline Flow

## Upload to Result

### 1. Ingestion
- The Streamlit Upload Page accepts a PDF and writes it to a temporary file.
- `run_pipeline.run(temp_path)` is called with that file path.
- `pipeline.ingest.ingest_source_data()` then calls `load_pdf()` because a file path is present.
- `load_pdf()` reads only page 2 of the PDF.
- Extraction order is:
  - `pdfplumber` table extraction
  - `pdfplumber` word-position extraction
  - `PyPDF2` text extraction
- Each extracted row is assigned a synthetic `row_id` like `row-0001`.

### 2. Filtering to Style Rows Only
- `pipeline.parser.parse_source_records()` starts by calling `pipeline.ingest.filter_style_rows()`.
- A row is kept only if it looks like a style row.
- The current gate is pack-size driven: `_is_style_candidate()` requires a token matching `\d+(PK|PP|PPK)`.
- Header and metadata rows are removed using hard-coded patterns such as:
  - `SUPPLIER`
  - `QTYEUROPE`
  - `DEPT STYLE DESCRIPTION`
  - `AW26 SOCKS KEYLINES`
  - `GRAND TOTAL`
- Ingestion also strips:
  - department prefixes like `D15`
  - trailing numeric tokens
  - known trailing non-style/program terms such as `FLATSEAM`, `COMFORT TOE`, `PRIMARK COTTON PROJECT`, `RECYCLED POLYESTER`
  - duplicate trailing color tokens

### 3. Parsing and Canonicalization
- `prepare_source_rows()` converts the filtered dataframe into `ParsedSourceRow` models.
- `parse_rows()` enriches each row via `parse_description()`.
- Parsing applies:
  - uppercase normalization
  - whitespace collapse
  - abbreviation expansion from `config/normalization_rules.json`
  - built-in length expansions such as `AS -> ANKLE`, `TL -> TRAINER LINER`, `QTR -> QUARTER`
- The parser then extracts:
  - `pack_size`
  - `color`
  - `segment`
  - `length_category`
  - `features`
  - `tokens`
  - `identity_tokens`
  - `variation_tokens`
  - `noise_tokens`
  - `family_signature`
  - `retrieval_keys`
- The current `canonical_description` is the expanded normalized description. There is no second canonical rewrite layer.

### 4. Proxy Loading
- `pipeline.proxy_loader.load_proxy_items()` opens an Oracle connection through `db.oracle_connection.get_connection()`.
- If Oracle is not configured, the loader returns an empty list and logs a warning.
- The loader:
  - describes the master and detail tables
  - resolves usable join columns and description columns from candidate name lists
  - fetches proxy rows
  - applies `parse_description()` to each proxy description
- This means source rows and proxy rows share the same normalization and attribute-extraction logic.

### 5. Deterministic Matching
- `pipeline.matcher.match_rows()` evaluates each parsed source row in stages.

#### Exact match stage
- If `source_row.canonical_description == proxy.canonical_description`, the row is immediately marked:
  - `status = matched`
  - `decision_stage = exact_match`
  - `confidence = 1.0`

#### Direct match stage
- If there is no exact match, `cluster_filter()` reduces the proxy set using:
  - `pack_size`
  - `segment`
  - `length_category`
- Each remaining candidate is scored by `compute_score()`.
- If the top score is strictly above `direct_accept_threshold` and is not tied, the row becomes:
  - `status = matched`
  - `decision_stage = direct_match`

#### Family retrieval stage
- If direct match is not strong enough, the matcher builds and queries an in-memory candidate index.
- Retrieval order is:
  - exact `family_signature`
  - intersection or single structured fields
  - `retrieval_keys` and `identity_tokens`
- Only the retrieved subset is scored in the family stage.
- If the top score is strictly above `family_accept_threshold` and is not tied, the row becomes:
  - `status = matched`
  - `decision_stage = family_match`
- Otherwise the row becomes:
  - `status = review`
  - `decision_stage = review_after_family`

### 6. Confidence Classification with `thresholds.json`
- `config/thresholds.json` currently contains:
  - `high_score_autoselect_threshold = 0.85`
  - `direct_accept_threshold = 0.85`
  - `family_accept_threshold = 0.9`
  - `review = 0.6`
  - `reject = 0.3`
- The live matcher uses:
  - `high_score_autoselect_threshold` as fallback default
  - `direct_accept_threshold`
  - `family_accept_threshold`
- The current matcher does not use the configured `review` or `reject` values.
- The current matcher emits `matched` and `review` statuses; it does not emit `reject` or `no_match`.

### 7. Exception Handling
- `pipeline.exception_handler.handle_exception_rows()` runs after matching.
- A row is added to the exception list when:
  - its `status` is `review`, or
  - it is `matched` but its top candidates still contain conflicting attributes
- The handler adds diagnostics that help the reviewer understand why the row is not cleanly resolved.

### 8. Payload Generation
- `run_pipeline.run()` always calls `build_ro_payloads()` after exception handling.
- That compatibility payload includes only rows already marked `matched`.
- The Streamlit RO Payload page uses a different path:
  - `_get_final_matches()` reads reviewed results from session state
  - `build_ro_payload()` builds workbook-ready MST, DTL, and SUB tables
  - `export_ro_payload()` writes the workbook to a download buffer
- Unresolved exceptions are excluded from the export shown in the frontend.

### 9. Frontend Interaction
- After a run, the Streamlit app stores:
  - the full `PipelineRunResult`
  - the uploaded filename
  - the current review decisions
- The pages then expose the pipeline state:
  - Parsed Data Page: parsed source rows
  - Matching Results Page: match summary and top candidates
  - Exception Page: manual resolution workflow
  - RO Payload Page: payload preview and Excel download

## Practical Outcome
- Backend `run()` gives a complete machine-produced snapshot of the run.
- The frontend adds the human review loop needed to finalize exception rows before export.
