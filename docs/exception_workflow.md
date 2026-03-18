# Exception Workflow

## When a Row Goes to Review
A row enters the exception workflow in two cases:

1. `match_rows()` returns `status="review"`
2. `match_rows()` returns `status="matched"` but the top candidates still contain `conflicting_attributes`

The second case is important: a row can be auto-matched and still appear on the Exception Page because the match is not considered clean.

## What Triggers Low Confidence or Review

### No decisive exact or direct match
- No canonical exact match exists.
- The direct-stage top score stays below `direct_accept_threshold`.

### Weak family-stage result
- No candidates are retrieved by the family retrieval step.
- or the top family candidate stays below `family_accept_threshold`.
- or the top family candidate crosses the threshold but still has strong family conflicts.

### Conflicting attributes
The exception handler treats any populated `conflicting_attributes` list as a reason to surface the row for review. Common conflict patterns come from the matcher:

- `identity_family_mismatch`
- `family_conflict:length_category_mismatch`
- `family_conflict:thermal_missing`
- `family_conflict:arch_missing`
- `family_conflict:cushion_missing`
- proxy-only identity conflicts such as audience or refinement over-specification

### Weak parsing signal
The exception handler can classify a row as `weak_parsing` when the parsed source row has neither:
- `family_signature`
- `identity_tokens`

That is a sign that the parser could not extract enough structure for confident retrieval or scoring.

## Exception Classification
`pipeline.exception_handler.handle_exception_rows()` adds a diagnostic label to each exception row.

### Current failure stages
- `conflicting_attributes`
- `ambiguous_ranking`
- `weak_parsing`

The handler also records:
- `diagnostic_summary`
- `family_signature`
- `identity_tokens`
- `retrieval_level`
- `retrieval_path`
- `retrieval_candidate_count`
- compact retrieval diagnostics

## Streamlit Review Workflow
The manual review UI lives on the Exception Page in `app/streamlit_app.py`.

### What the reviewer sees
- exception reason
- top candidates table
- candidate rank and score
- matched, missing, and conflicting attributes

### What the reviewer can do
- `Approve Mapping`
  - select one of the proposed top candidates
  - store the choice as a `ReviewedMatch` with `review_action="approve"`
- `Override Result`
  - choose any proxy from the full loaded proxy catalog
  - store the choice as a `ReviewedMatch` with `review_action="override"`
- `Clear Review`
  - remove the stored manual decision for that row

### Review notes
- Every exception row includes a free-text notes box.
- Notes are stored in `review_notes` on `ReviewedMatch`.

## How User Intervention Works
- Review decisions are stored in Streamlit session state, not in Oracle and not on disk.
- System-approved matches are preloaded into session state with:
  - `review_action="system"`
  - `review_status="system"`
- Manual approvals and overrides replace or add entries in that reviewed-results map.
- The RO Payload page uses these reviewed results as the final source of truth for export.

## What Kind of Ambiguity Exists

### Similar products in the same family
- Multiple proxies can share the same pack size, segment, and length category.
- The difference may only be in support features, thermal behavior, or small wording changes.

### Overspecified proxy descriptions
- A proxy can add audience or refinement terms not present in the source row.
- The matcher penalizes this, but the row may still remain review-worthy if multiple candidates are close.

### Cross-family wearable mismatches
- `CREW` vs `TRAINER LINER`
- `ANKLE` vs `TRAINER LINER`
- missing `THERMAL`
- missing `ARCH` or `CUSHION`

### Sparse parsing signal
- If the source row lacks a stable family signature or strong identity tokens, retrieval has less structure to work with.

### No retrieved candidates
- If family, structured, and token retrieval all miss, the matcher returns `review` with no candidates and the reviewer must decide whether to override.

## Effect on Payload Export
- Unresolved exception rows are excluded from the payload built on the RO Payload page.
- Only rows present in reviewed results as `status="matched"` with a `selected_proxy` are exported.
