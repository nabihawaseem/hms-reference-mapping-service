# Matching Logic

## Core behavior

Matching is implemented in `pipeline/matcher.py` and is fully deterministic.
Each source row is evaluated in fixed stage order with explicit diagnostics.

## Stage order per row

### Stage 0: mapping cache lookup

- Input key: normalized `ParsedSourceRow.raw_description`
- Source: `data/mapped_data.json` via `pipeline.mapping_cache`
- On hit:
  - resolve `proxy_code` to loaded proxy item (`find_proxy_item_by_code`)
  - return:
    - `status="matched"`
    - `decision_stage="cache_match"`
    - `confidence=1.0`
    - single top candidate (`score=1.0`)
- If mapped proxy code is missing from loaded proxy records, matcher raises `ValueError`.

### Stage 1: exact match

- `exact_match(source_row, proxy_records)` compares canonical descriptions.
- On hit:
  - build exact candidates
  - deterministic ranking
  - select rank 1
  - `decision_stage="exact_match"`, `reason="exact_match"`

### Stage 2: direct match

- Candidate reduction by `cluster_filter()` using:
  - `pack_size`
  - `segment`
  - `length_category`
- Special handling:
  - if raw description contains `BS`/`GS`, segment narrowing is skipped
- Candidates are scored (`compute_score`) and ranked (`rank_candidates`).
- Auto-select checks:
  - high-score rule
  - score-gap rule
  - single-candidate no-conflict rule

### Stage 3: family retrieval + family match

- Build/reuse candidate index from proxy items.
- Retrieve focused candidates (`retrieve_candidates_for_source`) in order:
  1. exact family signature
  2. structured-field intersections (or single structured field)
  3. retrieval keys + identity tokens
- If no retrieved candidates:
  - row goes to review with no candidates
- Else:
  - score + rank retrieved set
  - apply same three auto-select checks
  - matched or review outcome

### Stage 4: enrichment

After any matched outcome with selected proxy:

- resolve selected proxy code
- query `get_proxy_plan_attributes(pxitem_code)`
- write fields into `MatchResult`:
  - `gen_id`, `ndl_id`, `prodcatg_id`
  - `gen_ids`, `ndl_ids`, `prodcatg_ids`
  - `enrichment_attempted`, `enrichment_status`, `enrichment_pxitem_code`
- enrichment responses are cached per normalized proxy code inside one `match_rows` call.

## Scoring model (`compute_score`)

Scores are normalized ratio:

```text
score = clamp(raw_score / max_score, 0.0, 1.0)
```

Rounded to 4 decimals.

### Attribute contributions

- Structured attributes:
  - `pack_size`, `segment`, `length_category`, `color`
- `length_category` gets base weight + wearable bonus.
- Soft equivalence support:
  - segment groups (e.g. `BOYS` and `KIDS`)
  - length groups (`TRAINER`, `TRAINER LINER`, `LINER`)
- Features:
  - each source feature contributes weight if found on proxy.

### Identity contributions and penalties

Strong identity tokens:

- `ARCH`, `CUSHION`, `THERMAL`, `CORE`, `CREW`, `TRAINER`, `ANKLE`, `LINER`, `QUARTER`

Additional scoring logic:

- token-level strong identity rewards
- phrase reward for `TRAINER LINER`
- compound reward when multiple strong tokens align
- soft handling for `TRAINER LINER` vs `TRAINER` without crew/ankle conflict

Conflict penalties include:

- missing strong identity penalties
- family mismatch penalties:
  - `crew_vs_trainer_or_ankle`
  - `ankle_vs_trainer_liner`
  - `trainer_liner_vs_crew_or_ankle`
  - `length_category_mismatch`
  - `thermal_missing`
  - `arch_missing`
  - `cushion_missing`
- proxy-only identity penalties by category:
  - audience
  - merchandising
  - refinement
  - capped by configured max

Token overlap is added as low-weight tie-breaker.

## Candidate ranking

`rank_candidates()` sorts by:

1. higher score
2. fewer conflicts
3. more matched attributes
4. lower proxy ID

Only top 3 candidates are retained.

## Auto-select rules

### High-score rule

- Requires:
  - non-empty candidates
  - no tie for top score
  - top score strictly `>` threshold

Thresholds:

- direct stage: `direct_accept_threshold`
- family stage: `family_accept_threshold`

### Gap rule

- Requires:
  - at least 2 candidates
  - no top tie
  - top score >= `gap_autoselect_min_score`
  - top-second gap >= `gap_autoselect_min_gap`
  - no hard conflicts on top candidate

### Single-candidate rule

- Requires:
  - exactly one candidate
  - score >= `single_candidate_min_score`
  - no hard conflicts

## Active thresholds (`config/thresholds.json`)

- `high_score_autoselect_threshold = 0.85` (fallback default)
- `direct_accept_threshold = 0.84`
- `family_accept_threshold = 0.88`
- `single_candidate_min_score = 0.65`
- `gap_autoselect_min_score = 0.8`
- `gap_autoselect_min_gap = 0.08`

Present but not used for branching:

- `review`
- `reject`

## Output contract

`MatchResult` contains:

- `status`, `decision_stage`, `match_type`
- `selected_proxy`, `confidence`, `score_gap`
- `reason`
- `top_candidates`
- enrichment fields
- `debug_fields` (cache diagnostics + decision diagnostics + enrichment diagnostics)

Current emitted statuses are `matched` and `review` in this matcher path.
