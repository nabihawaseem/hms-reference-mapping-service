# Decisions and Tradeoffs

## Why a Deterministic Approach Was Chosen
The current repository is built around explicit merch attributes, not around a learned model.

Reasons visible in the implementation:

- Both source rows and proxy items are parsed through the same `parse_description()` logic.
- Matching decisions are explainable through matched, missing, and conflicting attributes, decision stage, and score gap.
- The review UI depends on ranked candidates and readable diagnostics.
- The test suite validates rule behavior directly.

Tradeoff:
- The system is transparent and tunable, but it only understands the patterns encoded in rules, token lists, and config.

## Why LLM Is Limited to Reranking
The codebase keeps any LLM-shaped layer out of the critical matching path.

Current state:
- `pipeline/llm_rerank.py` exists
- it only sorts by score
- it is not called by `run_pipeline.run()` or the Streamlit app

Why this boundary makes sense for this project:

- candidate generation and scoring already rely on auditable domain rules
- a future LLM can be inserted after deterministic retrieval, where the search space is small
- that preserves a controlled fallback path if an LLM is unavailable or too costly
- it also avoids letting an opaque model decide across the full proxy catalog

Tradeoff:
- The current build does not get semantic reranking benefits yet because the LLM layer is still only a placeholder.

## Why Thresholds Are Config-Driven
`pipeline.matcher.match_rows()` loads thresholds from `config/thresholds.json` at runtime instead of hard-coding acceptance levels in the match loop.

Benefits:
- tuning does not require code edits
- environments can use different confidence settings
- tests can patch thresholds and validate behavior under different acceptance policies

Tradeoff:
- config can drift away from actual behavior. That is already visible today because `review` and `reject` exist in config but are not used in the matcher.

## Why the System Is Read-Only Currently
The current project reads from Oracle but never writes back.

Evidence in the code:
- `db/oracle_connection.py` only returns a connection
- `pipeline.proxy_loader.py` only performs reads
- `pipeline.ro_builder.export_ro_payload()` only writes local Excel or CSV output
- Streamlit review decisions live only in session state

Why this is a reasonable stage boundary:
- matching logic and review workflow can be validated before any production write path exists
- exported workbooks make it easy to inspect MST, DTL, and SUB output without risking target data

Tradeoff:
- the system is not yet an end-to-end operational integration
- manual decisions are not persisted beyond the UI session

## Known Limitations

### PDF extraction is narrow
- Only page 2 is parsed.
- The ingestion path assumes the style data is present there.

### Style-row filtering is pack-size dependent
- Rows without a detectable pack-size token are dropped before parsing.

### Canonicalization is still shallow
- `canonical_description` is currently the expanded normalized description.
- There is no deeper synonym or product-taxonomy normalization layer.

### Some configured thresholds are not live
- `review` and `reject` are present in `thresholds.json` but unused.
- `no_match` exists in the pipeline summary model but is not emitted by the matcher.

### LLM reranking is not implemented in practice
- The placeholder rerank module is not integrated.

### Review persistence is session-local
- Approvals and overrides exist only in Streamlit session state.
- Reloading the app or starting a new session loses them.

### Oracle loading depends on heuristic column resolution
- The loader is flexible across similar schemas, but it still depends on candidate column names being present in the source tables.
