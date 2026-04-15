from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Any

import pandas as pd

from proxy_enrichment.common import (
    COLOR_HINT_CANDIDATE_COLUMNS,
    COLOR_HINT_KEYWORDS,
    build_distribution_from_plan_row,
    get_plan_value,
    get_row_value,
    normalize_color_text,
    qty_quantizer,
    to_clean_text,
    to_decimal,
    to_optional_int,
)
from utils.logger import get_logger

logger = get_logger(__name__)

_SIZE_FALLBACK_WARNING_LOGGED = False
_HISTORY_SOURCE_WARNING_LOGGED = False
_SIZE_RANGE_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*H?\s*-\s*(\d+(?:\.\d+)?)\s*H?\s*$", re.IGNORECASE)
_SIZE_SINGLE_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*H?\s*$", re.IGNORECASE)


def derive_color_hint_from_row(row: pd.Series) -> str | None:
    searchable_texts: list[str] = []
    normalized_column_map = {str(col).strip().lower().replace(" ", "").replace("_", ""): col for col in row.index}

    for candidate_column in COLOR_HINT_CANDIDATE_COLUMNS:
        key = candidate_column.strip().lower().replace(" ", "").replace("_", "")
        mapped_column = normalized_column_map.get(key)
        if mapped_column is None:
            continue
        value = to_clean_text(row.get(mapped_column))
        if value is not None:
            searchable_texts.append(value)

    if not searchable_texts:
        for column_name in row.index:
            value = row.get(column_name)
            if isinstance(value, str):
                cleaned = to_clean_text(value)
                if cleaned is not None:
                    searchable_texts.append(cleaned)

    if not searchable_texts:
        return None

    combined_text = normalize_color_text(" ".join(searchable_texts))
    for color in COLOR_HINT_KEYWORDS:
        if normalize_color_text(color) in combined_text:
            return color
    return None


def filter_il_candidates_by_color(
    plan_rows: list[dict[str, Any]],
    color_hint: str | None,
) -> tuple[list[dict[str, Any]], bool]:
    if not plan_rows or color_hint is None:
        return plan_rows, False

    normalized_hint = normalize_color_text(color_hint)
    matched_rows: list[dict[str, Any]] = []
    for plan_row in plan_rows:
        clr_desc = to_clean_text(get_plan_value(plan_row, "CLR_DESC"))
        if clr_desc is None:
            continue
        if normalized_hint in normalize_color_text(clr_desc):
            matched_rows.append(plan_row)

    if matched_rows:
        return matched_rows, False

    return plan_rows, True


def get_historical_il_distribution(
    proxy_code: str,
    color_hint: str | None = None,
    connection: Any | None = None,
) -> list[dict[str, Any]]:
    del connection
    global _HISTORY_SOURCE_WARNING_LOGGED
    if not _HISTORY_SOURCE_WARNING_LOGGED:
        logger.info(
            "Historical IL distribution source is not wired yet. "
            "Using max-size fallback until history tables are confirmed."
        )
        _HISTORY_SOURCE_WARNING_LOGGED = True
    logger.debug(
        "History distribution stub invoked for proxy_code=%s color_hint=%s",
        proxy_code,
        color_hint,
    )
    return []


def _parse_size_desc_rank_with_mode(size_desc: str | None) -> tuple[tuple[Decimal, Decimal, int], str] | None:
    cleaned = to_clean_text(size_desc)
    if cleaned is None:
        return None

    range_match = _SIZE_RANGE_PATTERN.match(cleaned)
    if range_match:
        lower_value = Decimal(range_match.group(1))
        upper_value = Decimal(range_match.group(2))
        lower = min(lower_value, upper_value)
        upper = max(lower_value, upper_value)
        return (upper, lower, 1), "size_desc_range"

    single_match = _SIZE_SINGLE_PATTERN.match(cleaned)
    if single_match:
        value = Decimal(single_match.group(1))
        return (value, value, 0), "size_desc_single"

    return None


def parse_size_desc_rank(size_desc: str | None) -> tuple[Decimal, Decimal, int] | None:
    parsed = _parse_size_desc_rank_with_mode(size_desc)
    if parsed is None:
        return None
    return parsed[0]


def resolve_max_size_il(
    plan_rows: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None, tuple[Decimal, Decimal, int] | None]:
    if not plan_rows:
        return None, None, None

    global _SIZE_FALLBACK_WARNING_LOGGED
    parsed_candidates: list[tuple[dict[str, Any], tuple[Decimal, Decimal, int], str]] = []
    for plan_row in plan_rows:
        size_desc = to_clean_text(get_plan_value(plan_row, "SIZE_DESC"))
        if size_desc is None:
            size_desc = to_clean_text(get_plan_value(plan_row, "size_desc"))
        parsed = _parse_size_desc_rank_with_mode(size_desc)
        if parsed is None:
            continue
        parsed_candidates.append((plan_row, parsed[0], parsed[1]))

    if parsed_candidates:
        def _parsed_sort_key(
            item: tuple[dict[str, Any], tuple[Decimal, Decimal, int], str]
        ) -> tuple[Decimal, Decimal, int, int, str]:
            plan_row, rank, _mode = item
            trandtl_pk = to_optional_int(get_plan_value(plan_row, "TRANDTL_PK"))
            il_reference = to_clean_text(get_plan_value(plan_row, "IL_REFERENCE")) or ""
            return (rank[0], rank[1], rank[2], trandtl_pk if trandtl_pk is not None else -1, il_reference)

        selected_plan_row, selected_rank, selected_mode = max(parsed_candidates, key=_parsed_sort_key)
        return selected_plan_row, selected_mode, selected_rank

    if not _SIZE_FALLBACK_WARNING_LOGGED:
        logger.info(
            "SIZE_DESC parsing was unavailable for max-size fallback; using raw numeric SIZE_ID ordering."
        )
        _SIZE_FALLBACK_WARNING_LOGGED = True

    def _size_id_sort_key(plan_row: dict[str, Any]) -> tuple[int, int, str]:
        size_id = to_optional_int(get_plan_value(plan_row, "SIZE_ID"))
        trandtl_pk = to_optional_int(get_plan_value(plan_row, "TRANDTL_PK"))
        il_reference = to_clean_text(get_plan_value(plan_row, "IL_REFERENCE")) or ""
        return (
            size_id if size_id is not None else -1,
            trandtl_pk if trandtl_pk is not None else -1,
            il_reference,
        )

    return max(plan_rows, key=_size_id_sort_key), "size_id_fallback", None


def allocate_qty_to_ils(
    total_qty: Any,
    il_distribution: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not il_distribution:
        return []

    total_decimal = to_decimal(total_qty)
    quantizer = qty_quantizer(total_qty)
    cleaned_distribution: list[dict[str, Any]] = []
    for item in il_distribution:
        il_reference = to_clean_text(item.get("il_reference"))
        weight = to_decimal(item.get("weight"))
        if il_reference is None or weight <= 0:
            continue
        cleaned_distribution.append({"il_reference": il_reference, "weight": weight})

    if not cleaned_distribution:
        return []

    if len(cleaned_distribution) == 1:
        only_item = cleaned_distribution[0]
        return [
            {
                "il_reference": only_item["il_reference"],
                "weight": only_item["weight"],
                "allocated_qty": total_decimal,
            }
        ]

    total_weight = sum(item["weight"] for item in cleaned_distribution)
    if total_weight <= 0:
        return []

    allocated_rows: list[dict[str, Any]] = []
    running_total = Decimal("0")
    for index, item in enumerate(cleaned_distribution):
        if index == len(cleaned_distribution) - 1:
            allocated_qty = total_decimal - running_total
        else:
            raw_allocated = (total_decimal * item["weight"]) / total_weight
            allocated_qty = raw_allocated.quantize(quantizer, rounding=ROUND_HALF_UP)
            running_total += allocated_qty

        allocated_rows.append(
            {
                "il_reference": item["il_reference"],
                "weight": item["weight"],
                "allocated_qty": allocated_qty,
            }
        )

    if allocated_rows:
        allocated_sum = sum((item["allocated_qty"] for item in allocated_rows), Decimal("0"))
        if allocated_sum != total_decimal:
            delta = total_decimal - allocated_sum
            allocated_rows[-1]["allocated_qty"] = allocated_rows[-1]["allocated_qty"] + delta

    return allocated_rows


def ensure_non_empty_il_selection(
    original_candidates: list[dict[str, Any]],
    filtered_candidates: list[dict[str, Any]],
    allocated_candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str | None, tuple[Decimal, Decimal, int] | None]:
    if allocated_candidates:
        return allocated_candidates, None, None

    if filtered_candidates:
        selected_row, fallback_mode, parsed_rank = resolve_max_size_il(filtered_candidates)
        if selected_row is not None:
            distribution = build_distribution_from_plan_row(selected_row)
            if distribution:
                return distribution, fallback_mode, parsed_rank

    if original_candidates:
        selected_row, fallback_mode, parsed_rank = resolve_max_size_il(original_candidates)
        if selected_row is not None:
            distribution = build_distribution_from_plan_row(selected_row)
            if distribution:
                return distribution, fallback_mode, parsed_rank

    return [], None, None


def resolve_ps_code(
    ps_candidates: list[dict[str, Any]],
    active_only: bool = True,
) -> list[str]:
    if not ps_candidates:
        return []

    candidate_rows = ps_candidates
    if active_only:
        candidate_rows = [row for row in ps_candidates if to_clean_text(get_row_value(row, "STATUS")) == "A"]

    seen_ps_codes: set[str] = set()
    ps_codes: list[str] = []
    for row in candidate_rows:
        ps_code = to_clean_text(get_row_value(row, "PS_CODE"))
        if ps_code is not None and ps_code not in seen_ps_codes:
            seen_ps_codes.add(ps_code)
            ps_codes.append(ps_code)
    return ps_codes
