from __future__ import annotations

from .constants import DEPT_TOKEN_RE, NUMERIC_TOKEN_RE
from .geometry import avg_y
from .models import Column, ParsedRow, Word


def parse_row(
    row_words: list[Word],
    period_columns: list[Column],
    total_column: Column,
    first_numeric_x: float,
) -> ParsedRow | None:
    descriptor_words = [word for word in row_words if word.x1 < first_numeric_x - 5]
    numeric_words = [word for word in row_words if NUMERIC_TOKEN_RE.fullmatch(word.text)]

    if not descriptor_words and not numeric_words:
        return None

    dept_id: str | None = None
    description_tokens: list[str] = []
    for word in sorted(descriptor_words, key=lambda item: item.x0):
        if dept_id is None and DEPT_TOKEN_RE.fullmatch(word.text):
            dept_id = word.text.upper()
            continue
        description_tokens.append(word.text)

    amounts: dict[str, int] = {}
    row_total: int | None = None
    validation_flags: list[str] = []

    for numeric_word in sorted(numeric_words, key=lambda item: item.x_center):
        target_column = _column_for_word(numeric_word, period_columns, total_column)
        value = int(numeric_word.text.replace(",", ""))
        if target_column.name == "Total":
            if row_total is not None:
                validation_flags.append("duplicate_total_value")
            row_total = value
            continue

        if target_column.name in amounts:
            validation_flags.append(f"duplicate_amount:{target_column.name}")
            amounts[target_column.name] += value
            continue

        amounts[target_column.name] = value

    return ParsedRow(
        dept_id=dept_id,
        style_description=" ".join(description_tokens).strip(),
        amounts=amounts,
        row_total=row_total,
        source_y=avg_y(row_words),
        source_top=min(word.top for word in row_words),
        source_bottom=max(word.bottom for word in row_words),
        validation_flags=validation_flags,
    )


def parse_grand_total(
    row_words: list[Word],
    period_columns: list[Column],
    total_column: Column,
) -> dict[str, int]:
    totals: dict[str, int] = {}

    for numeric_word in sorted(
        [word for word in row_words if NUMERIC_TOKEN_RE.fullmatch(word.text)],
        key=lambda item: item.x_center,
    ):
        target_column = _column_for_word(numeric_word, period_columns, total_column)
        totals[target_column.name] = int(numeric_word.text.replace(",", ""))

    return totals


def _column_for_word(
    word: Word,
    period_columns: list[Column],
    total_column: Column,
) -> Column:
    candidates = sorted([*period_columns, total_column], key=lambda column: column.x_center)
    in_boundary = [
        column for column in candidates if column.x_left <= word.x_center <= column.x_right
    ]
    if in_boundary:
        return min(in_boundary, key=lambda column: abs(column.x_center - word.x_center))

    return min(candidates, key=lambda column: abs(column.x_center - word.x_center))
