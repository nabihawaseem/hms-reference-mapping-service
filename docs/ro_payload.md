# RO Payload

## Payload Builders in the Codebase
`pipeline/ro_builder.py` exposes two payload builders:

- `build_ro_payloads()`
  - compatibility wrapper used inside `run_pipeline.run()`
  - returns a list of `ROPayload` models
- `build_ro_payload()`
  - workbook-oriented builder used by the Streamlit RO Payload page
  - returns three pandas dataframes keyed by worksheet name

For operational export, `build_ro_payload()` is the important path.

## How the Payload Is Built
`build_ro_payload()` receives:

- final matches
- parsed source rows
- loaded proxy items

It then:

1. coerces each match into a `ReviewedMatch`
2. skips anything that is not `status="matched"` or lacks a `selected_proxy`
3. joins the selected match back to the source row and the chosen proxy item
4. builds three table-shaped outputs: MST, DTL, and SUB

Each exported row gets a synthetic `ROENTRY_ID` in the form `RO_<row_id>`.

## MST Structure
Worksheet name: `HOMS_ROENTRY_MST`

Purpose:
- one row per finalized mapping
- stores the selected proxy and review status

Current fields:
- `ROENTRY_ID`
- `SOURCE_ROW_ID`
- `MATCH_STATUS`
- `REVIEW_ACTION`
- `REVIEW_STATUS`
- `SELECTED_PROXY_ID`
- `PROXY_CODE`
- `PROG_ID`
- `NDL_ID`
- `PRODCATG_ID`
- `MATCH_CONFIDENCE`
- `MATCH_REASON`
- `REVIEW_NOTE`

This sheet is the operational summary of the mapping decision.

## DTL Structure
Worksheet name: `HOMS_ROENTRY_DTL`

Purpose:
- one row per finalized mapping
- stores the source attributes alongside the selected proxy attributes

Current fields include:
- raw and canonical source description
- source `PACK_SIZE`, `COLOR`, `SEGMENT`, `LENGTH_CATEGORY`, `FEATURES`
- selected proxy description and canonical description
- selected proxy `PACK_SIZE`, `COLOR`, `SEGMENT`, `LENGTH_CATEGORY`, `FEATURES`
- confidence and reason

This sheet is the comparison detail used to inspect what the system actually matched.

## SUB Structure
Worksheet name: `HOMS_ROENTRY_SUB`

Purpose:
- one row per candidate shown for a finalized mapping
- keeps the ranked alternatives and diagnostics

Current fields:
- `ROENTRY_ID`
- `SOURCE_ROW_ID`
- `LINE_NO`
- `CANDIDATE_PROXY_ID`
- `CANDIDATE_PROXY_CODE`
- `CANDIDATE_DESCRIPTION`
- `CANDIDATE_RANK`
- `CANDIDATE_SCORE`
- `IS_SELECTED`
- `MATCHED_ATTRIBUTES`
- `MISSING_ATTRIBUTES`
- `CONFLICTING_ATTRIBUTES`

If the final selected proxy came from an override and was not already in `top_candidates`, the builder adds it as an extra SUB row so the export still reflects the chosen mapping.

## Why the Payload Is Exported Locally
The current system is read-only. That is visible in the code:

- Oracle access exists only in `db/oracle_connection.py` and `pipeline/proxy_loader.py`
- there is no insert, update, or stored-procedure path for RO payload data
- `export_ro_payload()` writes to:
  - an in-memory Excel buffer for Streamlit download
  - a local `.xlsx` file
  - or local `.csv` files

This keeps the pipeline safe while matching rules and review behavior are still being validated.

## How It Will Later Integrate with DB
The current code already separates payload shaping from transport. That is the future integration point.

Likely next step:

1. keep `build_ro_payload()` as the canonical table builder
2. add a writer layer that takes the MST, DTL, and SUB dataframes
3. insert those rows into the target Oracle tables inside a transaction
4. persist manual review metadata from Streamlit or another review client

Nothing in the current repository performs that write yet.

## Current Export Behavior in the Frontend
- The RO Payload page rebuilds the payload from reviewed results, not from the initial compatibility payload list.
- Unresolved exceptions are excluded from export.
- The user downloads a single Excel workbook generated on demand.
