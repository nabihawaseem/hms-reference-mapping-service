from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ProcessingMode(str, Enum):
    full = "full"
    parse_only = "parse_only"


class ProcessRequest(BaseModel):
    file_path: str = Field(
        ...,
        min_length=1,
        description="Path to an existing PDF file on the local filesystem.",
    )
    mode: ProcessingMode = Field(
        default=ProcessingMode.full,
        description="Pipeline mode. Allowed values: full, parse_only. Defaults to full.",
    )


class HealthResponse(BaseModel):
    status: str = "ok"


class ProcessError(BaseModel):
    error_type: str
    message: str
    context: dict[str, str] = Field(default_factory=dict)


class ProcessSummary(BaseModel):
    source_rows: int = 0
    proxy_items: int = 0
    matched_rows: int = 0
    review_rows: int = 0
    no_match_rows: int = 0
    exception_rows: int = 0
    ro_payloads: int = 0
    approved_rows: int = 0
    needs_approval_rows: int = 0


class CandidateResponse(BaseModel):
    proxy_id: int
    rank: int
    score: float
    matched_attributes: list[str] = Field(default_factory=list)
    missing_attributes: list[str] = Field(default_factory=list)
    conflicting_attributes: list[str] = Field(default_factory=list)


class PeriodAmountRecordResponse(BaseModel):
    period_id: str
    period_label: str | None = None
    wc_raw: str | None = None
    we_raw: str | None = None
    wc_date: str | None = None
    we_date: str | None = None
    pair_pack: int | None = None
    adj_amount: float | None = None
    amount: int


class ApprovedRowResponse(BaseModel):
    row_id: str
    status: str
    approval_status: str
    decision_stage: str
    reason: str
    match_reason: str
    confidence: float
    selected_proxy_id: int
    selected_proxy_code: str | None = None
    selected_proxy_description: str | None = None
    source_department: str | None = None
    source_description: str | None = None
    source_canonical_description: str | None = None
    document_name: str | None = None
    department: str | None = None
    description: str | None = None
    proxy: int | None = None
    proxy_description: str | None = None
    rg: str | None = None
    gen_id: str | None = None
    pair_pack: int | None = None
    january: float | None = None
    february: float | None = None
    march: float | None = None
    april: float | None = None
    may: float | None = None
    june: float | None = None
    july: float | None = None
    august: float | None = None
    september: float | None = None
    october: float | None = None
    november: float | None = None
    december: float | None = None
    january_adj: float | None = None
    february_adj: float | None = None
    march_adj: float | None = None
    april_adj: float | None = None
    may_adj: float | None = None
    june_adj: float | None = None
    july_adj: float | None = None
    august_adj: float | None = None
    september_adj: float | None = None
    october_adj: float | None = None
    november_adj: float | None = None
    december_adj: float | None = None
    total: float | None = None
    adj_total: float | None = None
    period_amount_records: list[PeriodAmountRecordResponse] = Field(default_factory=list)


class NeedsApprovalRowResponse(BaseModel):
    row_id: str
    status: str
    approval_status: str
    decision_stage: str | None = None
    reason: str | None = None
    match_reason: str | None = None
    confidence: float | None = None
    selected_proxy_id: int | None = None
    selected_proxy_code: str | None = None
    selected_proxy_description: str | None = None
    source_department: str | None = None
    source_description: str | None = None
    source_canonical_description: str | None = None
    document_name: str | None = None
    department: str | None = None
    description: str | None = None
    proxy: int | None = None
    proxy_description: str | None = None
    rg: str | None = None
    gen_id: str | None = None
    pair_pack: int | None = None
    january: float | None = None
    february: float | None = None
    march: float | None = None
    april: float | None = None
    may: float | None = None
    june: float | None = None
    july: float | None = None
    august: float | None = None
    september: float | None = None
    october: float | None = None
    november: float | None = None
    december: float | None = None
    january_adj: float | None = None
    february_adj: float | None = None
    march_adj: float | None = None
    april_adj: float | None = None
    may_adj: float | None = None
    june_adj: float | None = None
    july_adj: float | None = None
    august_adj: float | None = None
    september_adj: float | None = None
    october_adj: float | None = None
    november_adj: float | None = None
    december_adj: float | None = None
    total: float | None = None
    adj_total: float | None = None
    top_candidates: list[CandidateResponse] = Field(default_factory=list)
    exception_reason: str | None = None
    failure_stage: str | None = None
    diagnostic_summary: str | None = None
    retrieval_level: int | None = None
    retrieval_path: str | None = None
    retrieval_candidate_count: int | None = None
    retrieval_diagnostics: dict[str, Any] = Field(default_factory=dict)
    period_amount_records: list[PeriodAmountRecordResponse] = Field(default_factory=list)


class ProcessResponse(BaseModel):
    status: str
    file_path: str
    mode: ProcessingMode
    summary: ProcessSummary
    approved_rows: list[ApprovedRowResponse] = Field(default_factory=list)
    needs_approval_rows: list[NeedsApprovalRowResponse] = Field(default_factory=list)
    errors: list[ProcessError] = Field(default_factory=list)


class ProcessFolderRequest(BaseModel):
    input_folder: str = Field(
        ...,
        min_length=1,
        description="Path to an existing local folder containing PDF files.",
    )
    mode: ProcessingMode = Field(
        ...,
        description="Pipeline mode. Allowed values: full, parse_only.",
    )


class ProcessFolderFileResult(BaseModel):
    file_path: str
    status: str
    summary: ProcessSummary = Field(default_factory=ProcessSummary)
    approved_rows: list[ApprovedRowResponse] = Field(default_factory=list)
    needs_approval_rows: list[NeedsApprovalRowResponse] = Field(default_factory=list)
    errors: list[ProcessError] = Field(default_factory=list)


class ProcessFolderResponse(BaseModel):
    status: str
    input_folder: str
    mode: ProcessingMode
    total_files_found: int = 0
    total_files_processed: int = 0
    total_files_failed: int = 0
    summary: ProcessSummary = Field(default_factory=ProcessSummary)
    files: list[ProcessFolderFileResult] = Field(default_factory=list)


class N8NMatchedRow(BaseModel):
    source_row: str
    proxy_code: str | None = None
    proxy_description: str | None = None
    confidence: float
    pair_pack: int | None = None
    total_amount: float | None = None
    total_adj_amount: float | None = None
    period_amount_records: list[PeriodAmountRecordResponse] = Field(default_factory=list)


class N8NUnmatchedRow(BaseModel):
    source_row: str
    reason: str
    pair_pack: int | None = None
    total_amount: float | None = None
    total_adj_amount: float | None = None
    period_amount_records: list[PeriodAmountRecordResponse] = Field(default_factory=list)


class N8NProcessResponse(BaseModel):
    file_name: str
    matched_rows: list[N8NMatchedRow] = Field(default_factory=list)
    unmatched_rows: list[N8NUnmatchedRow] = Field(default_factory=list)
    error: str | None = None
