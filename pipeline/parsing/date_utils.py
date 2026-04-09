from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Sequence

from .constants import DATE_TOKEN_RE

_MONTH_LOOKUP: dict[str, tuple[int, str]] = {
    "JAN": (1, "January"),
    "FEB": (2, "February"),
    "MAR": (3, "March"),
    "APR": (4, "April"),
    "MAY": (5, "May"),
    "JUN": (6, "June"),
    "JUL": (7, "July"),
    "AUG": (8, "August"),
    "SEP": (9, "September"),
    "OCT": (10, "October"),
    "NOV": (11, "November"),
    "DEC": (12, "December"),
}
_DATE_SEPARATOR_RE = re.compile(r"[-/.\s]+")
_DAY_MONTH_TOKEN_RE = re.compile(r"^(?P<day>\d{1,2})(?:\s*[-/]\s*|\s+)(?P<month>[A-Za-z]{3,9})$")
_DAY_FIRST_DATE_WITH_YEAR_RE = re.compile(
    r"\b(?P<day>\d{1,2})[/-](?P<month>\d{1,2})[/-](?P<year>\d{4}|\d{2})\b"
)
_RELEVANT_BUYER_DATE_RE = re.compile(
    r"RELEVANT\s+BUYER(?:[^\d]{0,80})?(?P<date>\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2}))",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ParsedHeaderDateToken:
    raw_value: str
    normalized_value: str
    day: int
    month_number: int
    month_name: str


@dataclass(slots=True)
class AnchorYearResolution:
    anchor_year: int
    relevant_buyer_date: str | None
    source: str
    validation_flags: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PeriodDateResolution:
    period_label: str
    wc_raw: str | None
    we_raw: str | None
    wc_date: str | None
    we_date: str | None
    month_name: str | None
    month_number: int | None
    validation_flags: list[str] = field(default_factory=list)


def parse_header_date_token(token: str | None) -> ParsedHeaderDateToken | None:
    """Parse header tokens like `20-Aug`, `20 Aug`, or `20/Aug`."""
    if token is None:
        return None

    cleaned_token = _normalize_whitespace(token)
    if not cleaned_token:
        return None

    if not DATE_TOKEN_RE.fullmatch(cleaned_token):
        return None

    match = _DAY_MONTH_TOKEN_RE.fullmatch(cleaned_token)
    if match is None:
        return None

    day = int(match.group("day"))
    month_key = _normalize_month_key(match.group("month"))
    month_metadata = _MONTH_LOOKUP.get(month_key)
    if month_metadata is None:
        return None

    if day < 1 or day > 31:
        return None

    month_number, month_name = month_metadata
    normalized_value = f"{day:02d}-{month_key.title()}"
    return ParsedHeaderDateToken(
        raw_value=cleaned_token,
        normalized_value=normalized_value,
        day=day,
        month_number=month_number,
        month_name=month_name,
    )


def is_month_token(token: str | None) -> bool:
    if token is None:
        return False
    return _normalize_month_key(token) in _MONTH_LOOKUP


def parse_day_and_month_tokens(day_token: str | None, month_token: str | None) -> ParsedHeaderDateToken | None:
    if day_token is None or month_token is None:
        return None

    normalized_day = _normalize_whitespace(day_token)
    normalized_month = _normalize_whitespace(month_token)
    if not normalized_day.isdigit() or not is_month_token(normalized_month):
        return None

    return parse_header_date_token(f"{normalized_day}-{normalized_month}")


def resolve_anchor_year_from_document_text(
    document_text: str,
    *,
    fallback_anchor_year: int = 1900,
) -> AnchorYearResolution:
    normalized_text = _normalize_whitespace(document_text)
    if not normalized_text:
        return AnchorYearResolution(
            anchor_year=fallback_anchor_year,
            relevant_buyer_date=None,
            source="default_anchor_year",
            validation_flags=[
                "relevant_buyer_date_missing",
                f"period_anchor_year_fallback_default:{fallback_anchor_year}",
            ],
        )

    relevant_match = _RELEVANT_BUYER_DATE_RE.search(normalized_text)
    if relevant_match is not None:
        relevant_token = relevant_match.group("date")
        relevant_date = parse_day_first_date_with_year(relevant_token)
        if relevant_date is not None:
            return AnchorYearResolution(
                anchor_year=relevant_date.year,
                relevant_buyer_date=relevant_date.isoformat(),
                source="relevant_buyer_date",
                validation_flags=[],
            )

    flags: list[str] = ["relevant_buyer_date_missing_or_unparseable"]
    # Deterministic fallback order:
    # 1) first day-first date with year found in document text, then
    # 2) a fixed anchor year (1900 by default) when no dated token exists.
    for generic_match in _DAY_FIRST_DATE_WITH_YEAR_RE.finditer(normalized_text):
        generic_token = generic_match.group(0)
        generic_date = parse_day_first_date_with_year(generic_token)
        if generic_date is None:
            continue

        flags.append(f"period_anchor_year_fallback_document_date:{generic_date.isoformat()}")
        return AnchorYearResolution(
            anchor_year=generic_date.year,
            relevant_buyer_date=None,
            source="first_document_date",
            validation_flags=flags,
        )

    flags.append(f"period_anchor_year_fallback_default:{fallback_anchor_year}")
    return AnchorYearResolution(
        anchor_year=fallback_anchor_year,
        relevant_buyer_date=None,
        source="default_anchor_year",
        validation_flags=flags,
    )


def resolve_period_date_sequence(
    period_boundaries: Sequence[tuple[str, str | None, str | None]],
    *,
    anchor_year: int,
) -> list[PeriodDateResolution]:
    """Resolve WC/WE year values using ordered period progression with rollover."""
    current_year = anchor_year
    previous_marker: tuple[int, int] | None = None
    resolved_periods: list[PeriodDateResolution] = []

    for period_label, wc_raw, we_raw in period_boundaries:
        period_flags: list[str] = []
        wc_token = parse_header_date_token(wc_raw)
        we_token = parse_header_date_token(we_raw)

        if wc_raw is None:
            period_flags.append(f"period_wc_date_missing:{period_label}")
            period_flags.append(f"period_start_date_missing:{period_label}")
        elif wc_token is None:
            period_flags.append(f"period_wc_date_unparsed:{period_label}:{wc_raw}")
            period_flags.append(f"period_start_date_unparsed:{period_label}:{wc_raw}")

        if we_raw is None:
            period_flags.append(f"period_we_date_missing:{period_label}")
            period_flags.append(f"period_end_date_missing:{period_label}")
        elif we_token is None:
            period_flags.append(f"period_we_date_unparsed:{period_label}:{we_raw}")
            period_flags.append(f"period_end_date_unparsed:{period_label}:{we_raw}")

        marker_token = wc_token or we_token
        marker = (
            (marker_token.month_number, marker_token.day)
            if marker_token is not None
            else None
        )
        if marker is not None and previous_marker is not None and marker < previous_marker:
            current_year += 1
        if marker is not None:
            previous_marker = marker

        wc_date = _token_to_iso_date(
            token=wc_token,
            year=current_year,
            boundary_name="wc",
            period_label=period_label,
            period_flags=period_flags,
        )

        we_year = current_year
        if wc_token is not None and we_token is not None:
            if (we_token.month_number, we_token.day) < (wc_token.month_number, wc_token.day):
                we_year = current_year + 1
        we_date = _token_to_iso_date(
            token=we_token,
            year=we_year,
            boundary_name="we",
            period_label=period_label,
            period_flags=period_flags,
        )

        month_token = wc_token or we_token
        resolved_periods.append(
            PeriodDateResolution(
                period_label=period_label,
                wc_raw=wc_raw,
                we_raw=we_raw,
                wc_date=wc_date,
                we_date=we_date,
                month_name=month_token.month_name if month_token is not None else None,
                month_number=month_token.month_number if month_token is not None else None,
                validation_flags=period_flags,
            )
        )

    return resolved_periods


def parse_day_first_date_with_year(token: str | None) -> date | None:
    if token is None:
        return None

    cleaned_token = _normalize_whitespace(token)
    if not cleaned_token:
        return None

    token_match = _DAY_FIRST_DATE_WITH_YEAR_RE.fullmatch(cleaned_token)
    if token_match is None:
        return None

    day = int(token_match.group("day"))
    month = int(token_match.group("month"))
    year = _normalize_year(token_match.group("year"))

    try:
        return date(year, month, day)
    except ValueError:
        return None


def _token_to_iso_date(
    *,
    token: ParsedHeaderDateToken | None,
    year: int,
    boundary_name: str,
    period_label: str,
    period_flags: list[str],
) -> str | None:
    if token is None:
        return None

    try:
        return date(year, token.month_number, token.day).isoformat()
    except ValueError:
        period_flags.append(
            f"period_{boundary_name}_date_invalid:{period_label}:{token.normalized_value}:{year}"
        )
        if boundary_name == "wc":
            period_flags.append(
                f"period_start_date_unparsed:{period_label}:{token.normalized_value}"
            )
        else:
            period_flags.append(
                f"period_end_date_unparsed:{period_label}:{token.normalized_value}"
            )
        return None


def _normalize_month_key(token: str) -> str:
    return re.sub(r"[^A-Za-z]", "", token).upper()[:3]


def _normalize_whitespace(value: str) -> str:
    compact = re.sub(r"\s+", " ", value).strip()
    return _DATE_SEPARATOR_RE.sub("-", compact) if DATE_TOKEN_RE.fullmatch(compact) else compact


def _normalize_year(year_token: str) -> int:
    year = int(year_token)
    if len(year_token) == 4:
        return year
    return 2000 + year if year < 70 else 1900 + year
