from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from utils.logger import get_logger

logger = get_logger(__name__)

PROXY_CODE_ALIASES = ("proxy_code", "proxy", "pxitem_code")
QTY_ALIASES = ("qty", "quantity")
LOADING_DATE_ALIASES = ("loading_date", "wc_date", "we_date")
COLOR_HINT_CANDIDATE_COLUMNS = (
    "description",
    "proxy description",
    "proxy_description",
    "style",
    "program",
    "program_text",
)
COLOR_HINT_KEYWORDS = ("BLACK", "WHITE", "GREY", "GRAY", "NAVY", "BLUE", "PINK")
_DIGITS_ONLY_PATTERN = re.compile(r"^\d+$")
_PX_DIGITS_PATTERN = re.compile(r"^PX[-_\s]*0*(\d+)$", re.IGNORECASE)
_DECIMAL_WHOLE_NUMBER_PATTERN = re.compile(r"^\d+\.0+$")


def normalize_column_key(column_name: str) -> str:
    text = str(column_name).strip().lower()
    return "".join(ch for ch in text if ch.isalnum())


def find_column_name(columns: list[str], aliases: tuple[str, ...]) -> str | None:
    normalized_map = {normalize_column_key(col): col for col in columns}
    for alias in aliases:
        matched = normalized_map.get(normalize_column_key(alias))
        if matched is not None:
            return matched
    return None


def to_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return int(value)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    return int(value)


def to_clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.lower() == "nan":
        return None
    return text


def to_full_proxy_code(value: Any) -> str | None:
    cleaned_proxy_code = to_clean_text(value)
    if cleaned_proxy_code is None:
        return None

    if _DIGITS_ONLY_PATTERN.match(cleaned_proxy_code):
        return f"PX-{int(cleaned_proxy_code):06d}"

    if _DECIMAL_WHOLE_NUMBER_PATTERN.match(cleaned_proxy_code):
        return f"PX-{int(float(cleaned_proxy_code)):06d}"

    px_match = _PX_DIGITS_PATTERN.match(cleaned_proxy_code)
    if px_match:
        return f"PX-{int(px_match.group(1)):06d}"

    normalized = cleaned_proxy_code.upper()
    if normalized.startswith("PX"):
        return normalized
    return cleaned_proxy_code


def get_row_value(row: dict[str, Any], key: str) -> Any:
    normalized_row = {normalize_column_key(k): v for k, v in row.items()}
    return normalized_row.get(normalize_column_key(key))


def get_plan_value(plan_row: dict[str, Any], key: str) -> Any:
    return get_row_value(plan_row, key)


def unique_non_null_values(values: list[Any]) -> list[Any]:
    unique_values: list[Any] = []
    seen: set[Any] = set()
    for value in values:
        if value is None:
            continue
        if value in seen:
            continue
        seen.add(value)
        unique_values.append(value)
    return unique_values


def to_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if value is None:
        return default
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return default
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return default


def to_decimal_str(value: Any) -> str:
    decimal_value = to_decimal(value)
    normalized = decimal_value.normalize()
    if normalized == normalized.to_integral():
        return format(normalized.quantize(Decimal("1")), "f")
    return format(normalized, "f").rstrip("0").rstrip(".")


def serialize_size_rank(rank: tuple[Decimal, Decimal, int] | None) -> str | None:
    if rank is None:
        return None
    return f"{to_decimal_str(rank[0])}|{to_decimal_str(rank[1])}|{rank[2]}"


def qty_quantizer(total_qty: Any) -> Decimal:
    text = str(total_qty).strip() if total_qty is not None else ""
    if not text or text.lower() == "nan":
        return Decimal("1")
    if "." not in text:
        return Decimal("1")
    decimals = len(text.split(".", 1)[1])
    if decimals <= 0:
        return Decimal("1")
    return Decimal("1").scaleb(-decimals)


def normalize_color_text(value: str) -> str:
    normalized = str(value).upper()
    return normalized.replace("GREY", "GRAY")


def build_ps_lookup_key(
    pxitem_pk: Any,
    ndl_id: Any,
) -> tuple[Any, Any]:
    return (to_optional_int(pxitem_pk), ndl_id)


def extract_unique_il_references(plan_rows: list[dict[str, Any]]) -> list[str]:
    il_references: list[str] = []
    for plan_row in plan_rows:
        il_reference = to_clean_text(get_plan_value(plan_row, "IL_REFERENCE"))
        if il_reference is None:
            continue
        if il_reference not in il_references:
            il_references.append(il_reference)
    return il_references


def build_distribution_from_plan_row(plan_row: dict[str, Any]) -> list[dict[str, Any]]:
    il_reference = to_clean_text(get_plan_value(plan_row, "IL_REFERENCE"))
    if il_reference is None:
        return []
    return [{"il_reference": il_reference, "weight": Decimal("1")}]
