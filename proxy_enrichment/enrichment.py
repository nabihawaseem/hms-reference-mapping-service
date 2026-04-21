from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd

from proxy_enrichment.allocation import (
    allocate_qty_to_ils,
    derive_color_hint_from_row,
    ensure_non_empty_il_selection,
    filter_il_candidates_by_color,
    get_historical_il_distribution,
    parse_size_desc_rank,
    resolve_max_size_il,
    resolve_ps_code,
)
from proxy_enrichment.common import (
    LOADING_DATE_ALIASES,
    PROXY_CODE_ALIASES,
    QTY_ALIASES,
    build_ps_lookup_key,
    extract_unique_il_references,
    find_column_name,
    get_plan_value,
    serialize_size_rank,
    to_clean_text,
    to_decimal,
    to_decimal_str,
    to_optional_int,
    unique_non_null_values,
)
from proxy_enrichment.db_access import (
    build_in_clause,
    fetch_plan_rows_batch,
    fetch_ps_map,
    fetch_pxitem_map,
    fetch_size_master_map,
    get_plan_rows,
    get_ps_candidates,
    get_pxitem_pk,
    get_managed_connection,
)
from utils.logger import get_logger

logger = get_logger(__name__)


def _record_skip(
    skipped_rows: list[dict[str, Any]],
    skip_reason_counts: Counter,
    row_index: Any,
    proxy_code: str | None,
    reason: str,
    il_reference: str | None = None,
) -> None:
    entry = {
        "row_index": row_index,
        "proxy_code": proxy_code,
        "il_reference": il_reference,
        "reason": reason,
    }
    skipped_rows.append(entry)
    skip_reason_counts[reason] += 1
    logger.warning("Skipped row=%s proxy=%s il_reference=%s reason=%s", row_index, proxy_code, il_reference, reason)


def load_csv(path: str | Path) -> pd.DataFrame:
    return pd.read_csv(path)


def _build_output_columns(input_columns: list[str]) -> list[str]:
    output_columns: list[str] = []
    for column in ("proxy_code", "il_reference", "ps_code", "mapping_status", "qty", "loading_date"):
        if column not in output_columns:
            output_columns.append(column)
    for column in input_columns:
        if column not in output_columns:
            output_columns.append(column)
    return output_columns


def _build_base_row(
    row: pd.Series,
    proxy_column_name: str,
    qty_column_name: str,
    loading_date_column_name: str,
) -> dict[str, Any]:
    base = row.to_dict()
    if "proxy_code" not in base:
        base["proxy_code"] = row.get(proxy_column_name)
    if "qty" not in base:
        base["qty"] = row.get(qty_column_name)
    if "loading_date" not in base:
        base["loading_date"] = row.get(loading_date_column_name)
    return base


def _build_no_il_row(
    row: pd.Series,
    proxy_column_name: str,
    qty_column_name: str,
    loading_date_column_name: str,
) -> dict[str, Any]:
    output_row = _build_base_row(
        row=row,
        proxy_column_name=proxy_column_name,
        qty_column_name=qty_column_name,
        loading_date_column_name=loading_date_column_name,
    )
    output_row["il_reference"] = pd.NA
    output_row["ps_code"] = pd.NA
    output_row["mapping_status"] = "NO_IL"
    return output_row


def enrich_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    if df is None:
        raise ValueError("Input dataframe cannot be None.")

    input_columns = [str(col) for col in df.columns]
    proxy_column_name = find_column_name(input_columns, PROXY_CODE_ALIASES)
    qty_column_name = find_column_name(input_columns, QTY_ALIASES)
    loading_date_column_name = find_column_name(input_columns, LOADING_DATE_ALIASES)

    missing_columns: list[str] = []
    if proxy_column_name is None:
        missing_columns.append("proxy_code")
    if qty_column_name is None:
        missing_columns.append("qty")
    if loading_date_column_name is None:
        missing_columns.append("loading_date")
    if missing_columns:
        raise ValueError(
            "Missing required column(s): "
            + ", ".join(missing_columns)
            + ". Accepted aliases: "
            + "proxy_code/proxy/pxitem_code, qty/quantity, loading_date/wc_date/we_date."
        )

    skipped_rows: list[dict[str, Any]] = []
    skip_reason_counts: Counter = Counter()
    debug_failed_samples: list[dict[str, Any]] = []
    allocation_debug_samples: list[dict[str, Any]] = []
    pipeline_stage_debug: list[dict[str, Any]] = []
    pipeline_drop_counts: dict[str, int] = {
        "dropped_after_plan_fetch": 0,
        "dropped_after_color_filter": 0,
        "dropped_after_allocation": 0,
        "dropped_after_ps_stage": 0,
    }
    skipped_input_row_indexes: set[Any] = set()
    enriched_rows: list[dict[str, Any]] = []
    output_columns = _build_output_columns(input_columns)
    history_allocation_rows = 0
    max_size_fallback_rows = 0
    color_hint_no_db_match_rows = 0
    ps_missing_for_allocated_il_rows = 0
    il_rows_with_ps = 0
    il_rows_without_ps = 0
    ps_rows_returned_total = 0
    size_fallback_mode_counts: dict[str, int] = {
        "size_desc_range": 0,
        "size_desc_single": 0,
        "size_id_fallback": 0,
    }

    connection, _ = get_managed_connection(None)
    try:
        unique_proxy_codes = unique_non_null_values(
            [to_clean_text(value) for value in df[proxy_column_name].tolist()]
        )
        pxitem_map = fetch_pxitem_map(unique_proxy_codes, connection=connection)
        unique_pxitem_pks = unique_non_null_values(list(pxitem_map.values()))
        plan_map = fetch_plan_rows_batch(unique_proxy_codes, connection=connection)
        size_master_map = fetch_size_master_map(connection=connection)
        for proxy_plan_rows in plan_map.values():
            for plan_row in proxy_plan_rows:
                size_id = to_optional_int(get_plan_value(plan_row, "SIZE_ID"))
                size_desc = size_master_map.get(size_id) if size_id is not None else None
                if size_desc is None:
                    size_desc = to_clean_text(get_plan_value(plan_row, "SIZE_DESC"))
                if size_desc is None:
                    size_desc = to_clean_text(get_plan_value(plan_row, "size_desc"))
                if size_desc is not None:
                    plan_row["SIZE_DESC"] = size_desc
                    plan_row["size_desc"] = size_desc
        ps_map = fetch_ps_map(unique_pxitem_pks, connection=connection)

        for row_index, row in df.iterrows():
            proxy_code = to_clean_text(row.get(proxy_column_name))
            stage_debug: dict[str, Any] = {
                "row_index": row_index,
                "proxy_code": proxy_code,
                "pxitem_pk": None,
                "plan_rows_fetched": 0,
                "candidate_il_count_before_color_filter": 0,
                "candidate_il_count_after_color_filter": 0,
                "candidate_il_count_after_allocation": 0,
                "candidate_il_count_after_ps_stage": 0,
                "ps_candidate_count_total": 0,
                "ps_match_samples": [],
                "final_emitted_row_count": 0,
                "dropped_reason": None,
            }

            if proxy_code is None:
                skipped_input_row_indexes.add(row_index)
                stage_debug["dropped_reason"] = "missing_proxy_code"
                _record_skip(
                    skipped_rows,
                    skip_reason_counts,
                    row_index,
                    None,
                    "missing_proxy_code",
                )
                if len(pipeline_stage_debug) < 50:
                    pipeline_stage_debug.append(stage_debug)
                continue

            pxitem_pk = pxitem_map.get(proxy_code)
            if pxitem_pk is None:
                skipped_input_row_indexes.add(row_index)
                stage_debug["dropped_reason"] = "proxy_not_found"
                _record_skip(
                    skipped_rows,
                    skip_reason_counts,
                    row_index,
                    proxy_code,
                    "proxy_not_found",
                )
                if len(pipeline_stage_debug) < 50:
                    pipeline_stage_debug.append(stage_debug)
                continue
            stage_debug["pxitem_pk"] = pxitem_pk

            plan_rows = plan_map.get(proxy_code, [])
            stage_debug["plan_rows_fetched"] = len(plan_rows)
            if not plan_rows:
                skipped_input_row_indexes.add(row_index)
                stage_debug["dropped_reason"] = "dropped_after_plan_fetch"
                pipeline_drop_counts["dropped_after_plan_fetch"] += 1
                enriched_rows.append(
                    _build_no_il_row(
                        row=row,
                        proxy_column_name=proxy_column_name,
                        qty_column_name=qty_column_name,
                        loading_date_column_name=loading_date_column_name,
                    )
                )
                stage_debug["final_emitted_row_count"] = 1
                _record_skip(
                    skipped_rows,
                    skip_reason_counts,
                    row_index,
                    proxy_code,
                    "no_plan_rows",
                )
                if len(pipeline_stage_debug) < 50:
                    pipeline_stage_debug.append(stage_debug)
                continue

            color_hint = derive_color_hint_from_row(row)
            candidate_ils_before_color_filter = extract_unique_il_references(plan_rows)
            stage_debug["candidate_il_count_before_color_filter"] = len(candidate_ils_before_color_filter)
            filtered_plan_rows, color_hint_no_match = filter_il_candidates_by_color(plan_rows, color_hint)
            candidate_ils_after_color_filter = extract_unique_il_references(filtered_plan_rows)
            stage_debug["candidate_il_count_after_color_filter"] = len(candidate_ils_after_color_filter)

            if color_hint is not None and color_hint_no_match:
                color_hint_no_db_match_rows += 1
                stage_debug["color_hint_no_db_match"] = True
                logger.info(
                    "Color hint did not match DB CLR_DESC; using unfiltered ILs. row=%s proxy=%s color_hint=%s",
                    row_index,
                    proxy_code,
                    color_hint,
                )

            if not filtered_plan_rows:
                skipped_input_row_indexes.add(row_index)
                stage_debug["dropped_reason"] = "dropped_after_color_filter"
                pipeline_drop_counts["dropped_after_color_filter"] += 1
                enriched_rows.append(
                    _build_no_il_row(
                        row=row,
                        proxy_column_name=proxy_column_name,
                        qty_column_name=qty_column_name,
                        loading_date_column_name=loading_date_column_name,
                    )
                )
                stage_debug["final_emitted_row_count"] = 1
                _record_skip(
                    skipped_rows,
                    skip_reason_counts,
                    row_index,
                    proxy_code,
                    "no_plan_rows",
                )
                if len(pipeline_stage_debug) < 50:
                    pipeline_stage_debug.append(stage_debug)
                continue

            historical_distribution = get_historical_il_distribution(
                proxy_code=proxy_code,
                color_hint=color_hint,
                connection=connection,
            )
            candidate_il_set = set(candidate_ils_after_color_filter)
            history_distribution = [
                {
                    "il_reference": to_clean_text(item.get("il_reference")),
                    "weight": to_decimal(item.get("weight")),
                }
                for item in historical_distribution
                if to_clean_text(item.get("il_reference")) in candidate_il_set
                and to_decimal(item.get("weight")) > 0
            ]

            chosen_allocation_mode = "history"
            size_fallback_mode: str | None = None
            parsed_size_rank: tuple[Decimal, Decimal, int] | None = None
            distribution_for_allocation: list[dict[str, Any]] = []
            counted_size_mode = False

            if history_distribution:
                distribution_for_allocation = history_distribution
                history_allocation_rows += 1
            else:
                chosen_allocation_mode = "max_size_fallback"
                max_size_plan_row, size_fallback_mode, parsed_size_rank = resolve_max_size_il(filtered_plan_rows)
                if max_size_plan_row is not None:
                    il_reference = to_clean_text(get_plan_value(max_size_plan_row, "IL_REFERENCE"))
                    if il_reference is not None:
                        distribution_for_allocation = [{"il_reference": il_reference, "weight": Decimal("1")}]
                if distribution_for_allocation:
                    max_size_fallback_rows += 1
                    if size_fallback_mode is not None:
                        size_fallback_mode_counts[size_fallback_mode] = (
                            size_fallback_mode_counts.get(size_fallback_mode, 0) + 1
                        )
                        counted_size_mode = True

            ensured_distribution, ensured_size_mode, ensured_rank = ensure_non_empty_il_selection(
                original_candidates=plan_rows,
                filtered_candidates=filtered_plan_rows,
                allocated_candidates=distribution_for_allocation,
            )
            if not ensured_distribution:
                skipped_input_row_indexes.add(row_index)
                stage_debug["dropped_reason"] = "dropped_after_allocation"
                pipeline_drop_counts["dropped_after_allocation"] += 1
                enriched_rows.append(
                    _build_no_il_row(
                        row=row,
                        proxy_column_name=proxy_column_name,
                        qty_column_name=qty_column_name,
                        loading_date_column_name=loading_date_column_name,
                    )
                )
                stage_debug["final_emitted_row_count"] = 1
                _record_skip(
                    skipped_rows,
                    skip_reason_counts,
                    row_index,
                    proxy_code,
                    "no_plan_rows",
                )
                if len(pipeline_stage_debug) < 50:
                    pipeline_stage_debug.append(stage_debug)
                continue

            if not distribution_for_allocation:
                chosen_allocation_mode = "max_size_fallback_due_to_empty_allocation"
                if ensured_size_mode is not None:
                    size_fallback_mode = ensured_size_mode
                if ensured_rank is not None:
                    parsed_size_rank = ensured_rank
                max_size_fallback_rows += 1
                if size_fallback_mode is not None and not counted_size_mode:
                    size_fallback_mode_counts[size_fallback_mode] = (
                        size_fallback_mode_counts.get(size_fallback_mode, 0) + 1
                    )
                    counted_size_mode = True

            total_qty = row.get(qty_column_name)
            allocated_distributions = allocate_qty_to_ils(total_qty, ensured_distribution)
            if not allocated_distributions:
                fallback_distribution, fallback_size_mode, fallback_rank = ensure_non_empty_il_selection(
                    original_candidates=plan_rows,
                    filtered_candidates=filtered_plan_rows,
                    allocated_candidates=[],
                )
                if fallback_distribution:
                    chosen_allocation_mode = "max_size_fallback_due_to_empty_allocation"
                    if fallback_size_mode is not None:
                        size_fallback_mode = fallback_size_mode
                    if fallback_rank is not None:
                        parsed_size_rank = fallback_rank
                    if size_fallback_mode is not None and not counted_size_mode:
                        size_fallback_mode_counts[size_fallback_mode] = (
                            size_fallback_mode_counts.get(size_fallback_mode, 0) + 1
                        )
                        counted_size_mode = True
                    allocated_distributions = allocate_qty_to_ils(total_qty, fallback_distribution)

            if not allocated_distributions:
                skipped_input_row_indexes.add(row_index)
                stage_debug["dropped_reason"] = "dropped_after_allocation"
                pipeline_drop_counts["dropped_after_allocation"] += 1
                enriched_rows.append(
                    _build_no_il_row(
                        row=row,
                        proxy_column_name=proxy_column_name,
                        qty_column_name=qty_column_name,
                        loading_date_column_name=loading_date_column_name,
                    )
                )
                stage_debug["final_emitted_row_count"] = 1
                _record_skip(
                    skipped_rows,
                    skip_reason_counts,
                    row_index,
                    proxy_code,
                    "no_plan_rows",
                )
                if len(pipeline_stage_debug) < 50:
                    pipeline_stage_debug.append(stage_debug)
                continue

            allocated_il_references = [
                to_clean_text(item.get("il_reference")) for item in allocated_distributions
            ]
            stage_debug["candidate_il_count_after_allocation"] = len(
                {item for item in allocated_il_references if item is not None}
            )

            plan_row_by_il_reference: dict[str, dict[str, Any]] = {}
            for plan_row in filtered_plan_rows:
                il_reference = to_clean_text(get_plan_value(plan_row, "IL_REFERENCE"))
                if il_reference is None:
                    continue
                if il_reference not in plan_row_by_il_reference:
                    plan_row_by_il_reference[il_reference] = plan_row

            if len(allocation_debug_samples) < 20:
                selected_il_references = [
                    to_clean_text(item.get("il_reference")) for item in allocated_distributions
                ]
                selected_size_desc_values: list[str | None] = []
                for il_reference in selected_il_references:
                    selected_plan_row = plan_row_by_il_reference.get(il_reference or "")
                    selected_size_desc_values.append(
                        to_clean_text(get_plan_value(selected_plan_row, "SIZE_DESC"))
                        if selected_plan_row is not None
                        else None
                    )

                allocation_debug_samples.append(
                    {
                        "proxy_code": proxy_code,
                        "pxitem_pk": pxitem_pk,
                        "color_hint": color_hint,
                        "candidate_ils_before_color_filter": candidate_ils_before_color_filter,
                        "candidate_ils_after_color_filter": candidate_ils_after_color_filter,
                        "chosen_allocation_mode": chosen_allocation_mode,
                        "chosen_fallback_mode": size_fallback_mode,
                        "selected_il_references": selected_il_references,
                        "selected_size_desc_values": selected_size_desc_values,
                        "parsed_size_rank": serialize_size_rank(parsed_size_rank),
                        "weights": [to_decimal_str(item["weight"]) for item in allocated_distributions],
                        "allocated_qtys": [
                            to_decimal_str(item["allocated_qty"]) for item in allocated_distributions
                        ],
                    }
                )

            emitted_count = 0
            emitted_il_references_after_ps: set[str] = set()
            for allocation_item in allocated_distributions:
                il_reference = to_clean_text(allocation_item.get("il_reference"))
                if il_reference is None:
                    _record_skip(
                        skipped_rows,
                        skip_reason_counts,
                        row_index,
                        proxy_code,
                        "missing_il_reference",
                    )
                    continue

                plan_row = plan_row_by_il_reference.get(il_reference)
                if plan_row is None:
                    _record_skip(
                        skipped_rows,
                        skip_reason_counts,
                        row_index,
                        proxy_code,
                        "missing_il_reference",
                        il_reference=il_reference,
                    )
                    continue

                ndl_id = get_plan_value(plan_row, "NDL_ID")
                ps_key = build_ps_lookup_key(
                    pxitem_pk,
                    ndl_id,
                )
                ps_candidates = ps_map.get(ps_key, [])
                ps_candidate_count = len(ps_candidates)
                ps_rows_returned_total += ps_candidate_count
                stage_debug["ps_candidate_count_total"] = (
                    to_optional_int(stage_debug.get("ps_candidate_count_total")) or 0
                ) + ps_candidate_count
                ps_match_samples = stage_debug.get("ps_match_samples")
                if isinstance(ps_match_samples, list) and len(ps_match_samples) < 10:
                    ps_match_samples.append(
                        {
                            "pxitem_pk": pxitem_pk,
                            "il_reference": il_reference,
                            "ndl_id": ndl_id,
                            "ps_candidate_count": ps_candidate_count,
                        }
                    )

                ps_codes = resolve_ps_code(ps_candidates)

                if not ps_codes:
                    ps_missing_for_allocated_il_rows += 1
                    il_rows_without_ps += 1
                    if len(debug_failed_samples) < 20:
                        debug_failed_samples.append(
                            {
                                "proxy_code": proxy_code,
                                "pxitem_pk": pxitem_pk,
                                "il_reference": il_reference,
                                "NDL_ID": ndl_id,
                                "ps_candidate_count": ps_candidate_count,
                                "reason": "ps_missing_for_allocated_il",
                            }
                        )
                    enriched_row = _build_base_row(
                        row=row,
                        proxy_column_name=proxy_column_name,
                        qty_column_name=qty_column_name,
                        loading_date_column_name=loading_date_column_name,
                    )
                    enriched_row["il_reference"] = il_reference
                    enriched_row["qty"] = allocation_item.get("allocated_qty")
                    enriched_row["ps_code"] = pd.NA
                    enriched_row["mapping_status"] = "IL_MAPPED_PS_MISSING"
                    enriched_rows.append(enriched_row)
                    emitted_count += 1
                    emitted_il_references_after_ps.add(il_reference)
                    continue

                il_rows_with_ps += 1
                for ps_code in ps_codes:
                    enriched_row = _build_base_row(
                        row=row,
                        proxy_column_name=proxy_column_name,
                        qty_column_name=qty_column_name,
                        loading_date_column_name=loading_date_column_name,
                    )
                    enriched_row["il_reference"] = il_reference
                    enriched_row["qty"] = allocation_item.get("allocated_qty")
                    enriched_row["ps_code"] = ps_code
                    enriched_row["mapping_status"] = "IL_AND_PS_MAPPED"
                    enriched_rows.append(enriched_row)
                    emitted_count += 1
                    emitted_il_references_after_ps.add(il_reference)

            stage_debug["candidate_il_count_after_ps_stage"] = len(emitted_il_references_after_ps)
            stage_debug["final_emitted_row_count"] = emitted_count
            if emitted_count == 0:
                skipped_input_row_indexes.add(row_index)
                stage_debug["dropped_reason"] = "dropped_after_ps_stage"
                pipeline_drop_counts["dropped_after_ps_stage"] += 1
                enriched_rows.append(
                    _build_no_il_row(
                        row=row,
                        proxy_column_name=proxy_column_name,
                        qty_column_name=qty_column_name,
                        loading_date_column_name=loading_date_column_name,
                    )
                )
                stage_debug["final_emitted_row_count"] = 1
                _record_skip(
                    skipped_rows,
                    skip_reason_counts,
                    row_index,
                    proxy_code,
                    "dropped_after_ps_stage",
                )

            if len(pipeline_stage_debug) < 50:
                pipeline_stage_debug.append(stage_debug)
    finally:
        connection.close()

    if enriched_rows:
        enriched_df = pd.DataFrame(enriched_rows)
        for column in output_columns:
            if column not in enriched_df.columns:
                enriched_df[column] = pd.NA
        remaining_columns = [col for col in enriched_df.columns if col not in output_columns]
        enriched_df = enriched_df[output_columns + remaining_columns]
    else:
        enriched_df = pd.DataFrame(columns=output_columns)

    enriched_df.attrs["skipped_rows"] = skipped_rows
    enriched_df.attrs["skip_reason_counts"] = dict(skip_reason_counts)
    enriched_df.attrs["debug_failed_samples"] = debug_failed_samples
    enriched_df.attrs["allocation_debug_samples"] = allocation_debug_samples
    enriched_df.attrs["size_fallback_mode_counts"] = dict(size_fallback_mode_counts)
    enriched_df.attrs["pipeline_stage_debug"] = pipeline_stage_debug
    enriched_df.attrs["pipeline_drop_counts"] = dict(pipeline_drop_counts)
    enriched_df.attrs["skipped_input_rows"] = len(skipped_input_row_indexes)
    enriched_df.attrs["ps_match_mode"] = "PXITEM_FK + NDL_ID"
    enriched_df.attrs["il_rows_with_ps"] = il_rows_with_ps
    enriched_df.attrs["il_rows_without_ps"] = il_rows_without_ps
    enriched_df.attrs["ps_rows_returned_total"] = ps_rows_returned_total
    logger.info("Skip reason breakdown: %s", dict(skip_reason_counts))
    logger.info("Size fallback mode breakdown: %s", dict(size_fallback_mode_counts))
    logger.info("Pipeline drop breakdown: %s", dict(pipeline_drop_counts))
    logger.info(
        "PS matching mode: PXITEM_FK + NDL_ID. il_rows_with_ps=%d il_rows_without_ps=%d ps_rows_returned_total=%d",
        il_rows_with_ps,
        il_rows_without_ps,
        ps_rows_returned_total,
    )
    logger.info(
        "Allocation summary: history_rows=%d max_size_fallback_rows=%d color_hint_without_db_match_rows=%d ps_missing_for_allocated_il_rows=%d",
        history_allocation_rows,
        max_size_fallback_rows,
        color_hint_no_db_match_rows,
        ps_missing_for_allocated_il_rows,
    )
    logger.info(
        "Enrichment complete. input_rows=%d output_rows=%d skipped_rows=%d skipped_input_rows=%d",
        len(df),
        len(enriched_df),
        len(skipped_rows),
        len(skipped_input_row_indexes),
    )
    return enriched_df


def save_csv(df: pd.DataFrame, path: str | Path) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)


def _default_output_path(input_path: Path) -> Path:
    return input_path.with_name(f"{input_path.stem}_enriched{input_path.suffix}")


def _run_cli() -> None:
    parser = argparse.ArgumentParser(description="Enrich proxy-mapped CSV with IL references and PS codes.")
    parser.add_argument("input_csv", type=Path, help="Path to input CSV")
    parser.add_argument(
        "--output-csv",
        type=Path,
        default=None,
        help="Path to output CSV (default: <input>_enriched.csv)",
    )
    args = parser.parse_args()

    input_path: Path = args.input_csv
    output_path: Path = args.output_csv or _default_output_path(input_path)

    source_df = load_csv(input_path)
    enriched_df = enrich_dataframe(source_df)
    save_csv(enriched_df, output_path)

    skipped_rows = enriched_df.attrs.get("skipped_rows", [])
    logger.info(
        "Saved enriched CSV: %s (input_rows=%d, output_rows=%d, skipped_rows=%d)",
        output_path,
        len(source_df),
        len(enriched_df),
        len(skipped_rows),
    )


if __name__ == "__main__":
    _run_cli()
