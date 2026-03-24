from __future__ import annotations

import logging

from .constants import (
    DATE_BAND_BUFFER,
    DATE_BAND_LOOKBACK,
    DATE_TOKEN_RE,
    DATE_WORD_RE,
    DEFAULT_COLUMN_MARGIN,
    DEPT_TOKEN_RE,
    NUMERIC_CLUSTER_TOLERANCE,
    NUMERIC_TOKEN_RE,
    PERIOD_TOKEN_RE,
    TOTAL_TOKEN_RE,
)
from .date_utils import parse_header_date_token
from .geometry import avg_y, cluster_rows, looks_like_grand_total
from .models import Column, HeaderStructure, Word


def detect_header_structure(
    words: list[Word],
    y_tolerance: float,
    logger: logging.Logger,
) -> HeaderStructure:
    clustered_rows = cluster_rows(words, y_tolerance)
    header_row = _find_period_header_row(clustered_rows)
    period_columns = infer_period_columns(header_row)
    total_column = infer_total_column(header_row, words)
    assign_column_boundaries(period_columns, total_column)
    validation_flags = attach_period_dates(
        words,
        period_columns,
        header_row_top=min(word.top for word in header_row),
    )

    header_row_y = avg_y(header_row)
    data_rows = [row for row in clustered_rows if avg_y(row) > header_row_y]
    dept_rows = [
        row for row in data_rows if any(DEPT_TOKEN_RE.fullmatch(word.text) for word in row)
    ]
    if not dept_rows:
        raise ValueError("No data rows found below the detected period header row.")

    grand_total_rows = [row for row in data_rows if looks_like_grand_total(row)]
    data_top = min(word.top for word in dept_rows[0]) - 3
    data_bottom = (
        max(word.bottom for word in grand_total_rows[0]) + 3
        if grand_total_rows
        else max(word.bottom for word in words) + 1
    )

    logger.info(
        "Detected %s period columns, header band y=%.2f, data band %.2f-%.2f",
        len(period_columns),
        header_row_y,
        data_top,
        data_bottom,
    )

    return HeaderStructure(
        period_columns=period_columns,
        total_column=total_column,
        data_top=data_top,
        data_bottom=data_bottom,
        header_row_top=min(word.top for word in header_row),
        header_row_bottom=max(word.bottom for word in header_row),
        header_row_y=header_row_y,
        validation_flags=validation_flags,
    )


def infer_period_columns(header_row_words: list[Word]) -> list[Column]:
    row_words = sorted(header_row_words, key=lambda word: word.x0)
    period_columns: list[Column] = []

    index = 0
    while index < len(row_words) - 1:
        current_word = row_words[index]
        next_word = row_words[index + 1]
        if PERIOD_TOKEN_RE.fullmatch(current_word.text) and next_word.text.isdigit():
            period_number = next_word.text
            period_columns.append(
                Column(
                    name=f"Period {period_number}",
                    x_center=(current_word.x0 + next_word.x1) / 2,
                )
            )
            index += 2
            continue
        index += 1

    deduped_columns: list[Column] = []
    seen_names: set[str] = set()
    for column in sorted(period_columns, key=lambda item: item.x_center):
        if column.name in seen_names:
            continue
        deduped_columns.append(column)
        seen_names.add(column.name)

    if not deduped_columns:
        raise ValueError("Failed to infer any period columns from the header row.")

    return deduped_columns


def infer_total_column(header_row_words: list[Word], all_words: list[Word]) -> Column:
    total_candidates = [word for word in header_row_words if TOTAL_TOKEN_RE.fullmatch(word.text)]
    if total_candidates:
        rightmost_total = max(total_candidates, key=lambda word: word.x_center)
        return Column(name="Total", x_center=rightmost_total.x_center)

    numeric_words = [word for word in all_words if NUMERIC_TOKEN_RE.fullmatch(word.text)]
    if not numeric_words:
        raise ValueError("No numeric words were found while inferring the total column.")

    numeric_clusters = _cluster_numeric_x(numeric_words)
    rightmost_cluster_x, _ = max(numeric_clusters, key=lambda item: item[0])
    return Column(name="Total", x_center=rightmost_cluster_x)


def assign_column_boundaries(period_columns: list[Column], total_column: Column) -> None:
    all_columns = sorted([*period_columns, total_column], key=lambda column: column.x_center)

    for index, column in enumerate(all_columns):
        left_edge = (
            all_columns[index - 1].x_center if index > 0 else column.x_center - DEFAULT_COLUMN_MARGIN
        )
        right_edge = (
            all_columns[index + 1].x_center
            if index < len(all_columns) - 1
            else column.x_center + DEFAULT_COLUMN_MARGIN
        )
        column.x_left = (left_edge + column.x_center) / 2
        column.x_right = (column.x_center + right_edge) / 2


def attach_period_dates(
    words: list[Word],
    period_columns: list[Column],
    header_row_top: float,
) -> list[str]:
    validation_flags: list[str] = []
    leftmost_numeric_edge = min(column.x_left for column in period_columns)
    date_band_words = [
        word
        for word in words
        if word.x0 >= leftmost_numeric_edge - DATE_BAND_BUFFER
        and header_row_top - DATE_BAND_LOOKBACK <= word.top <= header_row_top - DATE_BAND_BUFFER
        and DATE_WORD_RE.fullmatch(word.text)
    ]
    if not date_band_words:
        return ["period_date_band_missing"]

    for column in period_columns:
        tokens = [
            word.text
            for word in sorted(date_band_words, key=lambda item: (item.top, item.x0))
            if column.x_left <= word.x_center <= column.x_right
        ]
        start_date, end_date = _parse_date_tokens(tokens)
        column.raw_start_date = start_date
        column.raw_end_date = end_date

        parsed_start = parse_header_date_token(start_date)
        parsed_end = parse_header_date_token(end_date)

        if parsed_start is None:
            column.start_date = start_date
            if start_date is None:
                validation_flags.append(f"period_start_date_missing:{column.name}")
            else:
                validation_flags.append(f"period_start_date_unparsed:{column.name}:{start_date}")
            column.month_name = None
            column.month_number = None
        else:
            column.start_date = parsed_start.normalized_value
            column.month_name = parsed_start.month_name
            column.month_number = parsed_start.month_number

        if parsed_end is None:
            column.end_date = end_date
            if end_date is None:
                validation_flags.append(f"period_end_date_missing:{column.name}")
            else:
                validation_flags.append(f"period_end_date_unparsed:{column.name}:{end_date}")
        else:
            column.end_date = parsed_end.normalized_value

    return validation_flags


def _find_period_header_row(clustered_rows: list[list[Word]]) -> list[Word]:
    period_rows = [
        row for row in clustered_rows if sum(PERIOD_TOKEN_RE.fullmatch(word.text) is not None for word in row)
    ]
    if not period_rows:
        raise ValueError("No row containing period headers was found.")

    return max(
        period_rows,
        key=lambda row: (
            sum(PERIOD_TOKEN_RE.fullmatch(word.text) is not None for word in row),
            avg_y(row),
        ),
    )


def _cluster_numeric_x(numeric_words: list[Word]) -> list[tuple[float, list[Word]]]:
    ordered_words = sorted(numeric_words, key=lambda word: word.x_center)
    clusters: list[list[Word]] = [[ordered_words[0]]]
    current_x = ordered_words[0].x_center

    for word in ordered_words[1:]:
        if abs(word.x_center - current_x) <= NUMERIC_CLUSTER_TOLERANCE:
            clusters[-1].append(word)
            current_x = sum(item.x_center for item in clusters[-1]) / len(clusters[-1])
            continue

        clusters.append([word])
        current_x = word.x_center

    return [
        (sum(word.x_center for word in cluster) / len(cluster), cluster) for cluster in clusters
    ]


def _parse_date_tokens(tokens: list[str]) -> tuple[str | None, str | None]:
    if not tokens:
        return None, None

    dates = [token for token in tokens if DATE_TOKEN_RE.fullmatch(token)]
    if not dates:
        return None, None

    start_date: str | None = None
    waiting_for_start = False
    for token in tokens:
        upper_token = token.upper()
        if upper_token == "WC":
            waiting_for_start = True
            continue
        if DATE_TOKEN_RE.fullmatch(token):
            if start_date is None and waiting_for_start:
                start_date = token
            elif start_date is None:
                start_date = token
            waiting_for_start = False

    return start_date or dates[0], dates[-1]
