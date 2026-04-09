from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float

    @property
    def x_center(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def y_center(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass(slots=True)
class Column:
    name: str
    x_center: float
    period_label: str | None = None
    x_left: float = 0.0
    x_right: float = 0.0
    wc_raw: str | None = None
    we_raw: str | None = None
    wc_date: str | None = None
    we_date: str | None = None
    period_validation_flags: list[str] = field(default_factory=list)
    raw_start_date: str | None = None
    raw_end_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    month_name: str | None = None
    month_number: int | None = None


@dataclass(slots=True)
class ParsedRow:
    dept_id: str | None
    style_description: str
    amounts: dict[str, int]
    row_total: int | None
    source_y: float
    source_top: float
    source_bottom: float
    ordered_period_amounts: list[int | None] = field(default_factory=list)
    validation_flags: list[str] = field(default_factory=list)


@dataclass(slots=True)
class HeaderStructure:
    period_columns: list[Column]
    total_column: Column
    data_top: float
    data_bottom: float
    header_row_top: float
    header_row_bottom: float
    header_row_y: float
    validation_flags: list[str] = field(default_factory=list)


@dataclass(slots=True)
class DocumentValidation:
    computed_totals: dict[str, int] = field(default_factory=dict)
    expected_totals: dict[str, int] = field(default_factory=dict)
    validation_flags: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ParsedPage:
    period_columns: list[Column]
    total_column: Column
    rows: list[ParsedRow]
    grand_total: dict[str, int] | None
    document_validation: DocumentValidation
    page_number: int | None = None
    relevant_buyer_date: str | None = None
    period_anchor_year: int | None = None
    period_anchor_year_source: str | None = None
