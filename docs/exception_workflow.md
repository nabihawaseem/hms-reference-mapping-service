# Exception Workflow

## Source of exception rows

`pipeline.exception_handler.handle_exception_rows(source_rows, match_results, proxy_items)` creates `ExceptionRow` items.

A row is included when:

1. `match_result.status == "review"`, or
2. `match_result.status == "matched"` and conflict condition is true

## Conflict condition details

Conflict detection is intentionally scoped:

- if selected proxy exists in top candidates:
  - only selected candidate conflicts are considered
- otherwise:
  - any candidate conflicts are considered

This means a matched row with conflicts only in non-selected alternatives is not treated as exception.

## Failure-stage classification

For each exception row, handler assigns `failure_stage` + `diagnostic_summary`.

Current failure stages:

- `conflicting_attributes`
- `weak_parsing`
- `no_retrieved_family_candidates`
- `ambiguous_ranking`

Classification logic considers:

- selected/top candidate conflicts
- missing source parsing signals (`family_signature`, `identity_tokens`)
- retrieval result (`retrieval_path == "no_candidates"`)
- candidate score ambiguity in review outcomes

## Retrieval diagnostics attached

When `proxy_items` are provided, handler rebuilds candidate index and re-runs retrieval for context.
`ExceptionRow` includes:

- `retrieval_level`
- `retrieval_path`
- `retrieval_candidate_count`
- compacted `retrieval_diagnostics` subset:
  - level1 hits
  - structured filters + hit counts
  - level3 retrieval-key / identity-token hit details
  - selected candidate count

## ExceptionRow fields

Each exception row carries:

- row identity and source description
- top candidates and original reason
- match status
- failure stage + diagnostic summary
- family signature + identity tokens
- retrieval diagnostics

## Streamlit exception review flow

UI page: `app/streamlit_app.py` -> Exception Page.

Per exception row reviewer can:

- `Approve Mapping`:
  - choose one candidate from ranked top list
  - stores reviewed match with `review_action="approve"`, `review_status="approved"`
- `Override Result`:
  - choose any proxy ID from loaded catalog
  - stores reviewed match with `review_action="override"`, `review_status="overridden"`
- `Clear Review`:
  - removes manual decision for that row

Review notes are stored in `review_notes`.

## Review-state behavior

- System-matched rows are preloaded as reviewed records with:
  - `review_action="system"`
  - `review_status="system"`
- Manual decisions overwrite row-level reviewed entry.
- State lives in Streamlit session only (not persisted to DB/file).

## Effect on payload export

RO export page includes only reviewed rows that satisfy:

- `status == "matched"`
- `selected_proxy` is not `None`

Rows still unresolved in exceptions are excluded from final export tables.
