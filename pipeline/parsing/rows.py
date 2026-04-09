from __future__ import annotations

from statistics import median

from .constants import DEPT_TOKEN_RE, NUMERIC_TOKEN_RE
from .geometry import avg_y
from .models import Column, ParsedRow, Word

_DESCRIPTOR_RIGHT_BUFFER = 5.0
_TEXT_COLUMN_CLUSTER_TOLERANCE = 18.0
_TEXT_SEGMENT_GAP_FLOOR = 12.0


def infer_text_column_starts(
    row_groups: list[list[Word]],
    first_numeric_x: float,
) -> list[float]:
    segment_starts: list[float] = []

    for row_words in row_groups:
        descriptor_words = _descriptor_words(row_words, first_numeric_x)
        for segment in _split_descriptor_segments(descriptor_words):
            segment_starts.append(segment[0].x0)

    if not segment_starts:
        return []

    ordered_starts = sorted(segment_starts)
    clusters: list[list[float]] = [[ordered_starts[0]]]

    for start in ordered_starts[1:]:
        current_cluster = clusters[-1]
        current_center = sum(current_cluster) / len(current_cluster)
        if abs(start - current_center) <= _TEXT_COLUMN_CLUSTER_TOLERANCE:
            current_cluster.append(start)
            continue
        clusters.append([start])

    return [sum(cluster) / len(cluster) for cluster in clusters]


def parse_row(
    row_words: list[Word],
    period_columns: list[Column],
    total_column: Column,
    first_numeric_x: float,
    text_column_starts: list[float] | None = None,
) -> ParsedRow | None:
    descriptor_words = _descriptor_words(row_words, first_numeric_x)
    numeric_words = [word for word in row_words if NUMERIC_TOKEN_RE.fullmatch(word.text)]

    if not descriptor_words and not numeric_words:
        return None

    dept_id: str | None = None
    for word in sorted(descriptor_words, key=lambda item: item.x0):
        if DEPT_TOKEN_RE.fullmatch(word.text):
            dept_id = word.text.upper()
            break

    description_tokens = _style_description_tokens(descriptor_words, text_column_starts)
    if not description_tokens:
        description_tokens = _fallback_description_tokens(descriptor_words)

    ordered_period_amounts: list[int | None] = [None] * len(period_columns)
    period_index_by_name = {
        column.name: index for index, column in enumerate(period_columns)
    }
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

        period_index = period_index_by_name.get(target_column.name)
        if period_index is None:
            continue

        existing_amount = ordered_period_amounts[period_index]
        if existing_amount is not None:
            validation_flags.append(f"duplicate_amount:{target_column.name}")
            value += existing_amount

        ordered_period_amounts[period_index] = value

    amounts = {
        period_columns[index].name: amount
        for index, amount in enumerate(ordered_period_amounts)
        if amount is not None
    }

    return ParsedRow(
        dept_id=dept_id,
        style_description=" ".join(description_tokens).strip(),
        amounts=amounts,
        row_total=row_total,
        source_y=avg_y(row_words),
        source_top=min(word.top for word in row_words),
        source_bottom=max(word.bottom for word in row_words),
        ordered_period_amounts=ordered_period_amounts,
        validation_flags=validation_flags,
    )


def _descriptor_words(row_words: list[Word], first_numeric_x: float) -> list[Word]:
    return [word for word in row_words if word.x1 < first_numeric_x - _DESCRIPTOR_RIGHT_BUFFER]


def _split_descriptor_segments(descriptor_words: list[Word]) -> list[list[Word]]:
    if not descriptor_words:
        return []

    ordered_words = sorted(descriptor_words, key=lambda item: item.x0)
    gap_threshold = _segment_gap_threshold(ordered_words)
    segments: list[list[Word]] = [[ordered_words[0]]]

    for word in ordered_words[1:]:
        gap = word.x0 - segments[-1][-1].x1
        if gap > gap_threshold:
            segments.append([word])
            continue
        segments[-1].append(word)

    return segments


def _segment_gap_threshold(descriptor_words: list[Word]) -> float:
    if len(descriptor_words) < 2:
        return _TEXT_SEGMENT_GAP_FLOOR

    gaps = [
        current_word.x0 - previous_word.x1
        for previous_word, current_word in zip(descriptor_words, descriptor_words[1:])
        if current_word.x0 > previous_word.x1
    ]
    if not gaps:
        return _TEXT_SEGMENT_GAP_FLOOR

    intra_column_gaps = [gap for gap in gaps if gap < _TEXT_SEGMENT_GAP_FLOOR]
    if not intra_column_gaps:
        return _TEXT_SEGMENT_GAP_FLOOR

    return max(_TEXT_SEGMENT_GAP_FLOOR, median(intra_column_gaps) * 2.5)


def _style_description_tokens(
    descriptor_words: list[Word],
    text_column_starts: list[float] | None,
) -> list[str]:
    if not text_column_starts or len(text_column_starts) < 2:
        return []

    style_segments: list[list[Word]] = []
    for segment in _split_descriptor_segments(descriptor_words):
        column_index = _nearest_text_column_index(segment[0].x0, text_column_starts)
        if column_index == 1:
            style_segments.append(segment)

    description_tokens: list[str] = []
    for segment in sorted(style_segments, key=lambda item: item[0].x0):
        for word in segment:
            if DEPT_TOKEN_RE.fullmatch(word.text):
                continue
            description_tokens.append(word.text)

    return description_tokens


def _fallback_description_tokens(descriptor_words: list[Word]) -> list[str]:
    description_tokens: list[str] = []
    for word in sorted(descriptor_words, key=lambda item: item.x0):
        if DEPT_TOKEN_RE.fullmatch(word.text):
            continue
        description_tokens.append(word.text)
    return description_tokens


def _nearest_text_column_index(x_start: float, text_column_starts: list[float]) -> int:
    return min(
        range(len(text_column_starts)),
        key=lambda index: abs(text_column_starts[index] - x_start),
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
