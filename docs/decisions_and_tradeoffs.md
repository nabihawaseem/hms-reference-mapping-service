# Decisions and Tradeoffs

## Deterministic matching over model-based ranking

### Decision

Use explicit rules and scored attributes instead of ML/LLM as primary matcher.

### Why

- same parser is applied to source and proxy data
- stage decisions are inspectable (`cache_match`, `exact_match`, `direct_match`, `family_match`, `review_after_family`)
- every candidate carries matched/missing/conflicting attributes
- exception UI relies on explainable diagnostics
- tests directly assert rule behavior

### Tradeoff

- high transparency and controllability
- lower semantic generalization for patterns not encoded in rules/config

## Cache-first matching path

### Decision

Mapped-data cache lookup is the first stage before exact/direct/family logic.

### Why

- preserves business-confirmed mappings for known descriptions
- bypasses noisy downstream score competition for established rows
- keeps deterministic fallback stages for cache misses

### Tradeoff

- cache quality and governance become critical
- stale cache entries can force incorrect selections if not maintained
- strict validation can fail run startup when cache format/content drifts

## Dynamic PDF layout parser instead of fixed coordinates

### Decision

Parse page words and infer columns/rows at runtime.

### Why

- robust against column shifts and auxiliary descriptor columns
- captures period date metadata and validation flags
- supports synthetic and real-layout test scenarios

### Tradeoff

- still tied to expected header shape (`Period`, `Total`, dept rows)
- only page index 1 is parsed currently

## Conservative style-row gate

### Decision

Keep only rows that contain pack-size marker.

### Why

- aggressively removes metadata/non-style rows
- reduces noisy candidates before matching

### Tradeoff

- valid styles without explicit pack-size token are dropped pre-match

## Config-driven scoring and thresholds

### Decision

Weights and acceptance thresholds come from JSON config files.

### Why

- tuning without code changes
- testability through patched config/threshold values

### Tradeoff

- config can drift from live branch logic
- example: `review` and `reject` keys exist but are not used in match branching

## Read-only Oracle integration

### Decision

System reads Oracle data and exports local payload files; no DB write-back.

### Why

- safe rollout while rules and review behavior are still evolving
- supports manual validation of MST/DTL/SUB outputs

### Tradeoff

- no end-to-end transactional integration yet
- review decisions are not persisted beyond Streamlit session state

## Process-local caches

### Decision

Use in-memory caches for proxy items, candidate index, and mapping file load.

### Why

- reduces repeated expensive I/O and index rebuilds
- improves interactive Streamlit responsiveness

### Tradeoff

- cache lifecycle is process-bound
- stale state risk exists unless refresh/clear helpers are used

## LLM rerank deferred

### Decision

Keep `pipeline/llm_rerank.py` as placeholder and do not include it in runtime pipeline.

### Why

- deterministic baseline is easier to validate and debug
- future LLM can be inserted after deterministic retrieval where candidate set is small

### Tradeoff

- no semantic reranking boost today
- current rerank module is non-operational placeholder

## Current known limitations

- parser reads only PDF page index 1.
- matcher currently emits `matched` and `review`; summary model still has `no_match`.
- canonical description is normalized-expanded text, not full ontology normalization.
- manual review data is session-local and ephemeral.
- proxy schema flexibility depends on candidate column-name lists being available in source tables.
