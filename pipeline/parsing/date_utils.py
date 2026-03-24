from __future__ import annotations

from dataclasses import dataclass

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


@dataclass(slots=True)
class ParsedHeaderDateToken:
    raw_value: str
    normalized_value: str
    day: int
    month_number: int
    month_name: str


def parse_header_date_token(token: str | None) -> ParsedHeaderDateToken | None:
    """Parse a header token like `29-Mar` into normalized month metadata."""
    if token is None:
        return None

    cleaned_token = token.strip()
    if not DATE_TOKEN_RE.fullmatch(cleaned_token):
        return None

    day_token, month_token = cleaned_token.split("-", maxsplit=1)
    month_key = month_token[:3].upper()
    month_metadata = _MONTH_LOOKUP.get(month_key)
    if month_metadata is None:
        return None

    day = int(day_token)
    month_number, month_name = month_metadata
    return ParsedHeaderDateToken(
        raw_value=cleaned_token,
        normalized_value=f"{day:02d}-{month_key.title()}",
        day=day,
        month_number=month_number,
        month_name=month_name,
    )
