from __future__ import annotations

from collections import defaultdict

from .models import Column, DocumentValidation, ParsedRow


def validate_row(row: ParsedRow) -> None:
    if row.row_total is None:
        row.validation_flags.append("missing_total")
        return

    summed_amounts = sum(row.amounts.values())
    if summed_amounts != row.row_total:
        row.validation_flags.append(f"total_mismatch:{summed_amounts}!={row.row_total}")


def validate_document(
    rows: list[ParsedRow],
    period_columns: list[Column],
    total_column: Column,
    grand_total: dict[str, int] | None,
) -> DocumentValidation:
    computed_totals: defaultdict[str, int] = defaultdict(int)
    validation_flags: list[str] = []

    for row in rows:
        for column_name, value in row.amounts.items():
            computed_totals[column_name] += value
        if row.row_total is not None:
            computed_totals[total_column.name] += row.row_total

    expected_totals = grand_total or {}
    if not grand_total:
        validation_flags.append("missing_grand_total")
    else:
        for column in [*period_columns, total_column]:
            expected_present = column.name in grand_total
            computed_present = column.name in computed_totals
            if not expected_present and not computed_present:
                continue

            expected_value = grand_total.get(column.name)
            computed_value = computed_totals.get(column.name, 0)
            if not expected_present:
                validation_flags.append(f"grand_total_missing_column:{column.name}")
                continue
            if not computed_present:
                validation_flags.append(f"computed_total_missing_column:{column.name}")
                continue
            if expected_value != computed_value:
                validation_flags.append(
                    f"grand_total_mismatch:{column.name}:{computed_value}!={expected_value}"
                )

    return DocumentValidation(
        computed_totals=dict(computed_totals),
        expected_totals=dict(expected_totals),
        validation_flags=validation_flags,
    )
