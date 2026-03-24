from __future__ import annotations

import sys
from pathlib import Path

from pydantic import BaseModel, Field

from models.match_models import MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceDocument, ParsedSourceRow
from pipeline.exception_handler import ExceptionRow, PipelineError, capture_exception, handle_exception_rows
from pipeline.ingest import ingest_source_data
from pipeline.matcher import match_rows
from pipeline.parser import parse_source_records
from pipeline.proxy_loader import load_proxy_items
from pipeline.ro_builder import ROPayload, build_ro_payloads
from utils.decorators import log_step, time_execution


class PipelineSummary(BaseModel):
    source_rows: int = 0
    proxy_items: int = 0
    matched_rows: int = 0
    review_rows: int = 0
    no_match_rows: int = 0
    exception_rows: int = 0
    ro_payloads: int = 0


class PipelineRunResult(BaseModel):
    input_file: str | None = None
    run_mode: str = "full"
    source_document: ParsedSourceDocument | None = None
    source_rows: list[ParsedSourceRow] = Field(default_factory=list)
    proxy_items: list[ProxyItem] = Field(default_factory=list)
    match_results: list[MatchResult] = Field(default_factory=list)
    exception_rows: list[ExceptionRow] = Field(default_factory=list)
    ro_payloads: list[ROPayload] = Field(default_factory=list)
    errors: list[PipelineError] = Field(default_factory=list)
    summary: PipelineSummary = Field(default_factory=PipelineSummary)


def _build_summary(
    source_rows: list[ParsedSourceRow],
    proxy_items: list[ProxyItem],
    match_results: list[MatchResult],
    exception_rows: list[ExceptionRow],
    ro_payloads: list[ROPayload],
) -> PipelineSummary:
    return PipelineSummary(
        source_rows=len(source_rows),
        proxy_items=len(proxy_items),
        matched_rows=sum(match_result.status == "matched" for match_result in match_results),
        review_rows=sum(match_result.status == "review" for match_result in match_results),
        no_match_rows=sum(match_result.status == "no_match" for match_result in match_results),
        exception_rows=len(exception_rows),
        ro_payloads=len(ro_payloads),
    )


def _extract_source_document(source_frame: object) -> ParsedSourceDocument | None:
    raw_source_document = getattr(source_frame, "attrs", {}).get("source_document")
    if isinstance(raw_source_document, ParsedSourceDocument):
        return raw_source_document
    if isinstance(raw_source_document, dict):
        return ParsedSourceDocument.model_validate(raw_source_document)
    return None


@time_execution
@log_step
def run_parse_only(file_path: str | Path | None = None) -> PipelineRunResult:
    """Execute only ingestion and parsing and return the partial pipeline state."""
    source_rows: list[ParsedSourceRow] = []
    source_document: ParsedSourceDocument | None = None
    errors: list[PipelineError] = []
    current_stage = "ingest_source_data"
    input_file = str(file_path) if file_path is not None else None

    try:
        source_frame = ingest_source_data(input_file)
        source_document = _extract_source_document(source_frame)
        current_stage = "parse_rows"
        source_rows = parse_source_records(source_frame)
    except Exception as exc:
        context = {"stage": current_stage}
        if input_file:
            context["input_file"] = input_file
        errors.append(capture_exception(exc, context))

    return PipelineRunResult(
        input_file=input_file,
        run_mode="parse_only",
        source_document=source_document,
        source_rows=source_rows,
        proxy_items=[],
        match_results=[],
        exception_rows=[],
        ro_payloads=[],
        errors=errors,
        summary=_build_summary(
            source_rows=source_rows,
            proxy_items=[],
            match_results=[],
            exception_rows=[],
            ro_payloads=[],
        ),
    )


@time_execution
@log_step
def run(file_path: str | Path | None = None) -> PipelineRunResult:
    """Execute the pipeline and return structured stage outputs."""
    source_rows: list[ParsedSourceRow] = []
    proxy_items: list[ProxyItem] = []
    match_results: list[MatchResult] = []
    exception_rows: list[ExceptionRow] = []
    ro_payloads: list[ROPayload] = []
    source_document: ParsedSourceDocument | None = None
    errors: list[PipelineError] = []
    current_stage = "ingest_source_data"
    input_file = str(file_path) if file_path is not None else None

    try:
        source_frame = ingest_source_data(input_file)
        source_document = _extract_source_document(source_frame)
        current_stage = "parse_rows"
        source_rows = parse_source_records(source_frame)
        current_stage = "load_proxy_items"
        proxy_items = load_proxy_items()
        current_stage = "match_rows"
        match_results = match_rows(source_rows, proxy_items)
        current_stage = "handle_exception_rows"
        exception_rows = handle_exception_rows(source_rows, match_results, proxy_items)
        current_stage = "build_ro_payloads"
        ro_payloads = build_ro_payloads(source_rows, match_results, proxy_items)
    except Exception as exc:
        context = {"stage": current_stage}
        if input_file:
            context["input_file"] = input_file
        errors.append(capture_exception(exc, context))

    return PipelineRunResult(
        input_file=input_file,
        run_mode="full",
        source_document=source_document,
        source_rows=source_rows,
        proxy_items=proxy_items,
        match_results=match_results,
        exception_rows=exception_rows,
        ro_payloads=ro_payloads,
        errors=errors,
        summary=_build_summary(
            source_rows=source_rows,
            proxy_items=proxy_items,
            match_results=match_results,
            exception_rows=exception_rows,
            ro_payloads=ro_payloads,
        ),
    )


if __name__ == "__main__":
    argument = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    print(run(argument).model_dump_json(indent=2))
