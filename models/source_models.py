from __future__ import annotations

from pydantic import BaseModel, Field


class PeriodColumnMetadata(BaseModel):
    name: str
    period_label: str | None = None
    x_center: float
    x_left: float
    x_right: float
    wc_raw: str | None = None
    we_raw: str | None = None
    wc_date: str | None = None
    we_date: str | None = None
    period_validation_flags: list[str] = Field(default_factory=list)
    raw_start_date: str | None = None
    raw_end_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    month_name: str | None = None
    month_number: int | None = None


class SourcePeriodAmount(BaseModel):
    period_id: str
    period_label: str | None = None
    wc_raw: str | None = None
    we_raw: str | None = None
    wc_date: str | None = None
    we_date: str | None = None
    period_validation_flags: list[str] = Field(default_factory=list)
    raw_start_date: str | None = None
    raw_end_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    month_name: str | None = None
    month_number: int | None = None
    pair_pack: int | None = None
    adj_amount: float | None = None
    amount: int


class SourceDocumentValidation(BaseModel):
    computed_totals: dict[str, int] = Field(default_factory=dict)
    expected_totals: dict[str, int] = Field(default_factory=dict)
    validation_flags: list[str] = Field(default_factory=list)


class ParsedSourceDocument(BaseModel):
    page_number: int | None = None
    relevant_buyer_date: str | None = None
    period_anchor_year: int | None = None
    period_anchor_year_source: str | None = None
    period_columns: list[PeriodColumnMetadata] = Field(default_factory=list)
    total_column: PeriodColumnMetadata | None = None
    grand_total: dict[str, int] = Field(default_factory=dict)
    document_validation: SourceDocumentValidation = Field(
        default_factory=SourceDocumentValidation
    )


class ParsedSourceRow(BaseModel):
    row_id: str
    dept_id: str | None = None
    raw_description: str
    canonical_description: str
    period_amounts: dict[str, int] = Field(default_factory=dict)
    row_total: int | None = None
    source_y: float | None = None
    source_top: float | None = None
    source_bottom: float | None = None
    validation_flags: list[str] = Field(default_factory=list)
    period_amount_records: list[SourcePeriodAmount] = Field(default_factory=list)
    pair_pack: int = 1
    monthly_values: dict[str, float] = Field(default_factory=dict)
    monthly_adjusted_values: dict[str, float] = Field(default_factory=dict)
    pack_size: str | None = None
    color: str | None = None
    segment: str | None = None
    length_category: str | None = None
    features: list[str] = Field(default_factory=list)
    normalized_description: str | None = None
    tokens: list[str] = Field(default_factory=list)
    identity_tokens: list[str] = Field(default_factory=list)
    variation_tokens: list[str] = Field(default_factory=list)
    noise_tokens: list[str] = Field(default_factory=list)
    family_signature: str | None = None
    retrieval_keys: list[str] = Field(default_factory=list)
