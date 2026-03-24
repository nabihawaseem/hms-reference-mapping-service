# Matching Logic

## Matching Strategy
The matcher is deterministic and stage-based. Every source row follows the same sequence:

1. exact canonical comparison
2. direct clustered scoring
3. family retrieval and rescoring
4. review if the result is still not trustworthy

This logic is implemented in `pipeline/matcher.py`.

## Exact Match Logic
- `exact_match()` compares `source_row.canonical_description` to every proxy item's `canonical_description`.
- A match is exact only when the strings are identical after parsing and normalization.
- If one or more exact matches exist:
  - candidates are wrapped with score `1.0`
  - candidates are ranked deterministically
  - the first candidate is selected
  - the final result is `status="matched"` and `decision_stage="exact_match"`

## Candidate Reduction Before Scoring

### Cluster Filtering
- `cluster_filter()` starts with the full proxy list.
- It tries to narrow that list using the source row's:
  - `pack_size`
  - `segment`
  - `length_category`
- Each filter is applied only if the source row has a value.
- A filter only replaces the working candidate set when it returns at least one proxy.
- This avoids emptying the candidate list just because a proxy field is sparse or missing.

### Family Retrieval Fallback
- If direct scoring does not auto-accept a match, the matcher uses `pipeline.candidate_retriever`.
- The retrieval index stores postings for:
  - `family_signature`
  - `pack_size`
  - `segment`
  - `length_category`
  - `identity_tokens`
  - `retrieval_keys`
- Retrieval order is:
  1. exact `family_signature`
  2. intersection of structured fields, then single structured fields
  3. `retrieval_keys` and `identity_tokens`
- Only the retrieved subset is scored in the family stage.

## Weighted Scoring
`compute_score()` compares one source row to one proxy item and returns a `MatchCandidate`.

### Base attribute weights
- `pack_size`: 30
- `length_category`: 25
- wearable length bonus: 12
- effective length contribution: 37
- `segment`: 20
- `color`: 5
- `feature`: 10 for each extracted feature

The first values come from `config/scoring_rules.json` plus the in-code default for the wearable length bonus.

### Strong identity logic
The scorer adds extra value when the proxy preserves strong wearable identity terms in the source row:

- `strong_identity`: 16 per token
- `strong_identity_phrase`: 24 for phrase matches such as `TRAINER LINER`
- `strong_identity_compound`: 14 when multiple strong identity tokens are preserved together

Strong identity tokens currently include:
- `ARCH`
- `CUSHION`
- `THERMAL`
- `CORE`
- `CREW`
- `TRAINER`
- `ANKLE`
- `LINER`
- `QUARTER`

### Token overlap
- `token_overlap` in config is `2`.
- The code halves this value before use, so overlap contributes `1.0` per overlapping source token.
- Token overlap is intentionally a small tie-breaker compared with structured attributes.

## Conflict and Penalty Logic
The scorer also subtracts points when the proxy disagrees with important identity signals.

### Missing or conflicting identity
- Missing strong identity terms reduce score and add entries to `conflicting_attributes`.
- If the source contains strong identity terms and none are preserved, the scorer adds `identity_family_mismatch`.

### Wearable-family conflicts
The scorer applies explicit penalties for mismatches such as:
- `crew_vs_trainer_or_ankle`
- `ankle_vs_trainer_liner`
- `trainer_liner_vs_crew_or_ankle`
- `length_category_mismatch`
- `thermal_missing`
- `arch_missing`
- `cushion_missing`

### Proxy-only identity penalties
- A proxy is penalized when it introduces identity tokens the source never expressed.
- Current configured penalties are:
  - audience token penalty: 8
  - merchandising token penalty: 6
  - refinement token penalty: 4
  - total cap: 18
- This is what stops overspecified proxies from beating a simpler but more faithful proxy.

## Confidence Calculation
- `raw_score` grows with matches and shrinks with conflicts.
- `max_score` is the score the candidate could have achieved for the available source signals.
- Final confidence is:

```text
confidence = clamp(raw_score / max_score, 0.0, 1.0)
```

- The result is rounded to four decimals.
- `rank_candidates()` then sorts candidates by:
  1. higher score
  2. fewer conflicts
  3. more matched attributes
  4. lower `proxy_id`
- Only the top 3 candidates are kept.

## Thresholds
The project loads `config/thresholds.json` at runtime.

### Live thresholds
- `high_score_autoselect_threshold = 0.85` (fallback default)
- `direct_accept_threshold = 0.85`
- `family_accept_threshold = 0.9`

### Config values not currently used
- `review = 0.6`
- `reject = 0.3`

These values exist in config, but `match_rows()` does not currently branch on them.

## Final Decision Logic

### `matched`
- Exact match found
- or direct-stage top candidate score is `> direct_accept_threshold` with no tied top score
- or family-stage top candidate score is `> family_accept_threshold` with no tied top score

### `review`
- No candidate was retrieved for the family stage
- or the best candidate stayed at/below the stage acceptance threshold
- or top candidates are tied at the same best score

### Not currently produced
- `reject`
- `no_match`

The summary model supports `no_match`, but the matcher does not currently emit it.

## Why Deterministic Matching Instead of ML
- Source rows and proxy items already carry structured merch signals after parsing, so the comparison problem is explicit rather than latent.
- The current codebase needs auditability through matched, missing, and conflicting attributes, decision stage, and score gap.
- Unit tests in `tests/test_mapping_cache.py` and `tests/test_exception_handler_conflicts.py` validate concrete rule behavior.
- There is no training dataset, model checkpoint, or model-serving path in the repo.
- Manual review is already built around ranked candidates and diagnostics. Deterministic scoring fits that workflow directly.
