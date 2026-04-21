# CSV Enrichment

This document describes the standalone CSV enrichment subsystem under `proxy_enrichment/`.

## Scope

The enrichment flow is independent from the PDF matching pipeline. It processes an input CSV and returns an enriched CSV using Oracle data.

Primary code:

- `proxy_enrichment/enrichment.py`
  - main orchestrator (`enrich_dataframe`) for batch fetch, row-wise stage flow, output emission, and diagnostics
- `proxy_enrichment/db_access.py`
  - Oracle SQL and batched DB fetch helpers (`PXITEM`, plan rows, size master, PS rows)
- `proxy_enrichment/allocation.py`
  - color-hint filtering, size fallback selection, qty allocation, and PS candidate post-processing
- `proxy_enrichment/common.py`
  - shared normalization/type helpers, aliases, and lookup-key helpers
- `proxy_enrichment/streamlit_enrichment_app.py`
  - Streamlit UI wrapper around `enrich_dataframe`

API exposure:

- `POST /enrich-csv` in `api_service/routes/enrichment.py`

## Inputs

Required CSV fields (aliases accepted):

- proxy code: `proxy_code` / `proxy` / `pxitem_code`
- quantity: `qty` / `quantity`
- loading date: `loading_date` / `wc_date` / `we_date`

Other columns are preserved.

## Outputs

Output rows include at least:

- `proxy_code`
- `il_reference`
- `ps_code`
- `mapping_status`
- `qty` (allocated qty)
- `loading_date`

`mapping_status` values:

- `IL_AND_PS_MAPPED`
- `IL_MAPPED_PS_MISSING`
- `NO_IL`

## Database Access Pattern

Batch-first pattern (no per-row DB loop in `enrich_dataframe`):

1. Proxy map:
   - `SMPL.FR_PXITEM_MST` (`PXITEM_CODE` -> `TRANMST_PK`)
2. Plan rows (with color):
    - `SMPL.FR_PXITEM_MST` -> `SMPL.FR_PXITEM_DTL` -> `SMPL.VW_PLAN_DTL`
    - `LEFT JOIN SMPL.SMPL_COLOR_MST` for `CLR_DESC`
3. Size master:
   - `SMPL.SMPL_SIZE_MST` (`SIZE_ID` -> `SIZE_DESC`)
4. PS candidates:
   - `SMPL.SMPL_PSCODE_MST` filtered by relevant `PXITEM_FK`
   - runtime PS linkage uses `PXITEM_FK + NDL_ID` (not `ART_ID/SIZE_ID/CLR_ID`)
   - optional active-only filter can be applied by `STATUS = 'A'`

Oracle `IN` clauses are generated with dynamic named placeholders (`:px0, :px1, ...`) via `build_in_clause(...)`.

## Enrichment Stages

Per input row:

1. Resolve proxy via batch map.
2. Get plan rows for proxy.
3. Derive optional color hint from row text fields.
4. Color filter by `CLR_DESC`:
   - if hint matches at least one IL, use matched subset
   - if hint matches none, fallback to original IL set
5. Allocation:
   - try `get_historical_il_distribution(...)` (currently stub; returns empty)
   - fallback to max-size IL using `SIZE_DESC` parsing
   - if still empty, enforce non-empty selection via `ensure_non_empty_il_selection(...)`
6. PS mapping after IL allocation:
    - if PS exists, emit `IL_AND_PS_MAPPED`
    - if PS missing, still emit row with `ps_code = NA` and `IL_MAPPED_PS_MISSING`

Rows with no IL at all emit `NO_IL` and are tracked as dropped stages.

## How IL Reference Is Matched To Proxy Code

IL reference is not matched by text. It is resolved by relational joins:

1. Start from input `proxy_code`.
2. Resolve proxy item PK from `SMPL.FR_PXITEM_MST`:
   - `PXITEM_CODE = :proxy_code` -> `TRANMST_PK` (proxy item PK).
3. Resolve plan detail links from `SMPL.FR_PXITEM_DTL`:
   - `TRANMSTPK_FK = TRANMST_PK`.
4. Join `SMPL.VW_PLAN_DTL`:
   - `VW_PLAN_DTL.TRANDTL_PK = FR_PXITEM_DTL.TRANDTLPK_FK`.
5. Take `VW_PLAN_DTL.SMPL_REF_NO` as the emitted `il_reference`.

In short: `proxy_code` -> `TRANMST_PK` -> `TRANDTLPK_FK` -> `TRANDTL_PK` -> `SMPL_REF_NO (il_reference)`.

## Size Fallback Rules

When history is unavailable:

1. Prefer parsed `SIZE_DESC`:
   - ranges: `5-6`, `10-13`, `12H-13H`, `4-6H`
   - single numeric values also supported
2. If `SIZE_DESC` cannot be parsed for all candidates:
   - fallback to raw numeric `SIZE_ID` ordering

## Diagnostics (DataFrame attrs)

`enrich_dataframe` writes:

- `skipped_rows`
- `skip_reason_counts`
- `debug_failed_samples`
- `allocation_debug_samples`
- `size_fallback_mode_counts`
- `pipeline_stage_debug` (first 50 rows)
- `pipeline_drop_counts`
- `skipped_input_rows`
- `ps_match_mode` (`PXITEM_FK + NDL_ID`)
- `il_rows_with_ps`
- `il_rows_without_ps`
- `ps_rows_returned_total`

## Running

CLI:

```bash
python -m proxy_enrichment.enrichment input/TRO-MRP/Proxy-approved-rows(in).csv --output-csv input/TRO-MRP/Proxy-approved-rows(out).csv
```

Streamlit:

```bash
streamlit run proxy_enrichment/streamlit_enrichment_app.py
```

API:

- `POST /enrich-csv` with multipart file field `file` (`.csv`)
