# RO Payload

## Builders in `pipeline/ro_builder.py`

Two payload APIs exist:

- `build_ro_payloads(source_rows, match_results, proxy_items)`
  - compatibility list output (`list[ROPayload]`)
  - called by backend `run_pipeline.run()`
- `build_ro_payload(final_matches, source_rows, proxy_items)`
  - table output (`dict[str, DataFrame]`)
  - used by Streamlit RO export page

For UI export and operational review, `build_ro_payload()` is the active path.

## Input contract for `build_ro_payload`

Inputs:

- finalized match objects (`MatchResult` or `ReviewedMatch`)
- parsed source rows
- loaded proxy items

Processing:

1. coerce each input to `ReviewedMatch`
2. keep only `status="matched"` rows with `selected_proxy`
3. join selected mapping to source row + proxy item
4. write rows into MST, DTL, SUB datasets

`ROENTRY_ID` format is always `RO_<SOURCE_ROW_ID>`.

## Worksheet outputs

### 1) `HOMS_ROENTRY_MST`

One row per finalized mapping.

Columns:

- `ROENTRY_ID`
- `SOURCE_ROW_ID`
- `MATCH_STATUS`
- `REVIEW_ACTION`
- `REVIEW_STATUS`
- `SELECTED_PROXY_ID`
- `PROXY_CODE`
- `PROG_ID`
- `GEN_IDS`
- `GEN_ID_STATUS`
- `NDL_ID`
- `PRODCATG_ID`
- `MATCH_CONFIDENCE`
- `MATCH_REASON`
- `REVIEW_NOTE`

Notes:

- `PROG_ID` is populated from `match_result.gen_id` (legacy column naming).
- `GEN_IDS` is pipe-joined list of all candidate GEN IDs from enrichment.
- `GEN_ID_STATUS` stores enrichment state (`accepted`, `ambiguous_gen_id`, `not_found`, etc.).

### 2) `HOMS_ROENTRY_DTL`

One row per finalized mapping with side-by-side source vs selected proxy fields.

Includes:

- source description and parsed attributes
- selected proxy description and parsed attributes
- match confidence and reason

### 3) `HOMS_ROENTRY_SUB`

Candidate detail table for each finalized mapping.

Columns:

- candidate proxy id/code/description
- rank and score
- selected flag
- matched/missing/conflicting attribute lists

If selected proxy is not present in top candidates (override case), builder appends a synthetic selected SUB row so output remains consistent.

## Export behavior (`export_ro_payload`)

Supports three output styles:

1. File-like handle (`BytesIO`/stream):
  - writes multi-sheet Excel workbook
2. Path ending `.xlsx`/`.xlsm` or no suffix:
  - writes workbook at target path
3. Directory-like path with non-Excel suffix:
  - creates folder and writes one CSV per sheet

No database writes occur in this module.

## Streamlit usage path

`app/streamlit_app.py` RO page:

- builds final matches from reviewed session state
- calls `build_ro_payload(...)`
- previews each sheet in tabs
- exports workbook to download button

Rows still unresolved in exception workflow are excluded because they never become final matched reviewed rows.
