from __future__ import annotations

from pathlib import Path
import re

from models.match_models import MatchCandidate, MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.exception_handler import ExceptionRow
from run_pipeline import PipelineRunResult

from .schemas import (
    ApprovedRowResponse,
    CandidateResponse,
    NeedsApprovalRowResponse,
    PeriodAmountRecordResponse,
    ProcessError,
    ProcessResponse,
    ProcessSummary,
    ProcessingMode,
)

# Business requirement: only these decision stages are considered approved.
# Any other outcome (including exact_match) is treated as needs_approval.
_APPROVED_DECISION_STAGES = {"cache_match", "direct_match", "family_match"}
_CALENDAR_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
_SOURCE_MONTH_KEYS = tuple(month_name.capitalize() for month_name in _CALENDAR_MONTHS)
_SOURCE_MONTH_BY_API_MONTH = dict(zip(_CALENDAR_MONTHS, _SOURCE_MONTH_KEYS))
_SOURCE_ADJ_MONTH_BY_API_MONTH = {
    api_month: f"{source_month}_adj"
    for api_month, source_month in _SOURCE_MONTH_BY_API_MONTH.items()
}
_RG_TAIL_TOKEN = r"(?:SC|DC|CL|PH|STCL|LT)"
_RG_PATTERN = re.compile(
    rf"(?P<needle>\d+(?:\.\d+)?N)\s*(?P<inch>\d+(?:\.\d+)?\"?)\s*(?P<tail>{_RG_TAIL_TOKEN}(?:\s*{_RG_TAIL_TOKEN})*)",
    re.IGNORECASE,
)
_RG_FALLBACK_PATTERN = re.compile(
    r"(?P<needle>\d+(?:\.\d+)?N)\s*(?P<inch>\d+(?:\.\d+)?\"?)",
    re.IGNORECASE,
)


def _resolve_gen_id(match_result: MatchResult | None) -> str | None:
    if match_result is None:
        return None

    if match_result.gen_id is not None:
        return str(match_result.gen_id)

    if match_result.gen_ids:
        return " | ".join(str(gen_id) for gen_id in match_result.gen_ids)

    return None


def _resolve_rg(proxy_item: ProxyItem | None) -> str | None:
    if proxy_item is None:
        return None

    description = str(proxy_item.description or "").upper()
    if not description:
        return None

    matches = list(_RG_PATTERN.finditer(description))
    if matches:
        rg_match = matches[-1]
        needle = rg_match.group("needle").upper()
        inch = rg_match.group("inch")
        tail_tokens = re.findall(_RG_TAIL_TOKEN, rg_match.group("tail").upper())
        if tail_tokens:
            inch_style_separator = "" if inch.endswith('"') else " "
            return f"{needle} {inch}{inch_style_separator}{tail_tokens[0]}" + (
                f" {' '.join(tail_tokens[1:])}" if len(tail_tokens) > 1 else ""
            )
        return f"{needle} {inch}"

    fallback_matches = list(_RG_FALLBACK_PATTERN.finditer(description))
    if fallback_matches:
        rg_match = fallback_matches[-1]
        return f"{rg_match.group('needle').upper()} {rg_match.group('inch')}"

    return None


def _to_float_or_none(value: object) -> float | None:
    if value is None:
        return None

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _month_amounts(source_row: ParsedSourceRow | None) -> dict[str, float | None]:
    month_amounts: dict[str, float | None] = {
        month_name: None for month_name in _CALENDAR_MONTHS
    }
    if source_row is None:
        return month_amounts

    resolved_from_monthly_values: set[str] = set()
    for api_month, source_month in _SOURCE_MONTH_BY_API_MONTH.items():
        resolved_value = _to_float_or_none(source_row.monthly_values.get(source_month))
        month_amounts[api_month] = resolved_value
        if resolved_value is not None:
            resolved_from_monthly_values.add(api_month)

    for amount_record in source_row.period_amount_records:
        month_name = str(amount_record.month_name or "").strip().lower()
        if month_name not in month_amounts or month_name in resolved_from_monthly_values:
            continue

        amount = float(amount_record.amount)
        current_value = month_amounts[month_name]
        if current_value is None:
            month_amounts[month_name] = amount
            continue

        month_amounts[month_name] = current_value + amount

    return month_amounts


def _adjusted_month_amounts(
    source_row: ParsedSourceRow | None,
    month_amounts: dict[str, float | None],
) -> dict[str, float | None]:
    adjusted_amounts: dict[str, float | None] = {
        month_name: None for month_name in _CALENDAR_MONTHS
    }
    if source_row is None:
        return adjusted_amounts

    for api_month, source_adj_month in _SOURCE_ADJ_MONTH_BY_API_MONTH.items():
        adjusted_amounts[api_month] = _to_float_or_none(
            source_row.monthly_adjusted_values.get(source_adj_month)
        )

    pair_pack = source_row.pair_pack if source_row.pair_pack > 0 else 1
    for month_name, month_value in month_amounts.items():
        if adjusted_amounts[month_name] is not None or month_value is None:
            continue

        adjusted_amounts[month_name] = month_value * float(pair_pack) / 12.0

    return adjusted_amounts


def _resolve_pair_pack(source_row: ParsedSourceRow | None) -> int | None:
    if source_row is None:
        return None
    if source_row.pair_pack > 0:
        return source_row.pair_pack
    return 1


def _sum_month_values(values: dict[str, float | None]) -> float | None:
    resolved_values = [value for value in values.values() if value is not None]
    if not resolved_values:
        return None
    return float(sum(resolved_values))


def _resolve_total(
    source_row: ParsedSourceRow | None,
    month_amounts: dict[str, float | None],
) -> float | None:
    if source_row is None:
        return None
    if source_row.row_total is not None:
        return float(source_row.row_total)
    return _sum_month_values(month_amounts)


def _resolve_adj_total(
    source_row: ParsedSourceRow | None,
    adjusted_amounts: dict[str, float | None],
    total: float | None,
) -> float | None:
    adjusted_total = _sum_month_values(adjusted_amounts)
    if adjusted_total is not None:
        return adjusted_total
    if source_row is None or total is None:
        return None

    pair_pack = _resolve_pair_pack(source_row)
    if pair_pack is None:
        return None

    return total * float(pair_pack) / 12.0


def _map_candidate(candidate: MatchCandidate) -> CandidateResponse:
    return CandidateResponse(
        proxy_id=candidate.proxy_id,
        rank=candidate.rank,
        score=candidate.score,
        matched_attributes=list(candidate.matched_attributes),
        missing_attributes=list(candidate.missing_attributes),
        conflicting_attributes=list(candidate.conflicting_attributes),
    )


def _map_pipeline_error(error: object) -> ProcessError:
    if hasattr(error, "model_dump"):
        payload = error.model_dump(mode="python")
        return ProcessError(
            error_type=str(payload.get("error_type", "PipelineError")),
            message=str(payload.get("message", "")),
            context=dict(payload.get("context", {})),
        )

    return ProcessError(error_type=error.__class__.__name__, message=str(error), context={})


def _period_amount_records(source_row: ParsedSourceRow | None) -> list[PeriodAmountRecordResponse]:
    if source_row is None:
        return []

    records: list[PeriodAmountRecordResponse] = []
    for amount_record in source_row.period_amount_records:
        records.append(
            PeriodAmountRecordResponse(
                period_id=amount_record.period_id,
                period_label=amount_record.period_label,
                wc_raw=amount_record.wc_raw,
                we_raw=amount_record.we_raw,
                wc_date=amount_record.wc_date,
                we_date=amount_record.we_date,
                amount=int(amount_record.amount),
            )
        )
    return records


def _build_summary(
    result: PipelineRunResult,
    approved_count: int,
    needs_approval_count: int,
) -> ProcessSummary:
    summary = result.summary
    return ProcessSummary(
        source_rows=summary.source_rows,
        proxy_items=summary.proxy_items,
        matched_rows=summary.matched_rows,
        review_rows=summary.review_rows,
        no_match_rows=summary.no_match_rows,
        exception_rows=summary.exception_rows,
        ro_payloads=summary.ro_payloads,
        approved_rows=approved_count,
        needs_approval_rows=needs_approval_count,
    )


def _is_approved_match(match_result: MatchResult, exception_row: ExceptionRow | None) -> bool:
    return (
        exception_row is None
        and match_result.status == "matched"
        and match_result.selected_proxy is not None
        and match_result.decision_stage in _APPROVED_DECISION_STAGES
    )


def _build_approved_row(
    match_result: MatchResult,
    source_row: ParsedSourceRow | None,
    proxy_item: ProxyItem | None,
    *,
    document_name: str | None,
) -> ApprovedRowResponse:
    month_amounts = _month_amounts(source_row)
    adjusted_month_amounts = _adjusted_month_amounts(source_row, month_amounts)
    total = _resolve_total(source_row, month_amounts)
    adj_total = _resolve_adj_total(source_row, adjusted_month_amounts, total)
    source_department = source_row.dept_id if source_row is not None else None
    source_description = source_row.raw_description if source_row is not None else None
    selected_proxy_id = int(match_result.selected_proxy)
    selected_proxy_code = proxy_item.proxy_code if proxy_item is not None else None
    selected_proxy_description = proxy_item.description if proxy_item is not None else None
    rg_value = _resolve_rg(proxy_item)
    gen_id_value = _resolve_gen_id(match_result)

    return ApprovedRowResponse(
        row_id=match_result.row_id,
        status=match_result.status,
        approval_status="approved",
        decision_stage=match_result.decision_stage,
        reason=match_result.reason,
        match_reason=match_result.reason,
        confidence=match_result.confidence,
        selected_proxy_id=selected_proxy_id,
        selected_proxy_code=selected_proxy_code,
        selected_proxy_description=selected_proxy_description,
        source_department=source_department,
        source_description=source_description,
        source_canonical_description=(
            source_row.canonical_description if source_row is not None else None
        ),
        document_name=document_name,
        department=source_department,
        description=source_description,
        proxy=selected_proxy_id,
        proxy_description=selected_proxy_description,
        rg=rg_value,
        gen_id=gen_id_value,
        pair_pack=_resolve_pair_pack(source_row),
        january=month_amounts["january"],
        february=month_amounts["february"],
        march=month_amounts["march"],
        april=month_amounts["april"],
        may=month_amounts["may"],
        june=month_amounts["june"],
        july=month_amounts["july"],
        august=month_amounts["august"],
        september=month_amounts["september"],
        october=month_amounts["october"],
        november=month_amounts["november"],
        december=month_amounts["december"],
        january_adj=adjusted_month_amounts["january"],
        february_adj=adjusted_month_amounts["february"],
        march_adj=adjusted_month_amounts["march"],
        april_adj=adjusted_month_amounts["april"],
        may_adj=adjusted_month_amounts["may"],
        june_adj=adjusted_month_amounts["june"],
        july_adj=adjusted_month_amounts["july"],
        august_adj=adjusted_month_amounts["august"],
        september_adj=adjusted_month_amounts["september"],
        october_adj=adjusted_month_amounts["october"],
        november_adj=adjusted_month_amounts["november"],
        december_adj=adjusted_month_amounts["december"],
        total=total,
        adj_total=adj_total,
        period_amount_records=_period_amount_records(source_row),
    )


def _build_needs_approval_row(
    match_result: MatchResult,
    source_row: ParsedSourceRow | None,
    exception_row: ExceptionRow | None,
    proxy_item: ProxyItem | None,
    *,
    document_name: str | None,
) -> NeedsApprovalRowResponse:
    fallback_candidates = exception_row.top_candidates if exception_row is not None else []
    top_candidates = match_result.top_candidates or fallback_candidates
    month_amounts = _month_amounts(source_row)
    adjusted_month_amounts = _adjusted_month_amounts(source_row, month_amounts)
    total = _resolve_total(source_row, month_amounts)
    adj_total = _resolve_adj_total(source_row, adjusted_month_amounts, total)
    source_department = source_row.dept_id if source_row is not None else None
    source_description = source_row.raw_description if source_row is not None else None
    selected_proxy_code = proxy_item.proxy_code if proxy_item is not None else None
    selected_proxy_description = proxy_item.description if proxy_item is not None else None
    rg_value = _resolve_rg(proxy_item)
    gen_id_value = _resolve_gen_id(match_result)

    return NeedsApprovalRowResponse(
        row_id=match_result.row_id,
        status=match_result.status,
        approval_status="unapproved",
        decision_stage=match_result.decision_stage,
        reason=match_result.reason,
        match_reason=match_result.reason,
        confidence=match_result.confidence,
        selected_proxy_id=match_result.selected_proxy,
        selected_proxy_code=selected_proxy_code,
        selected_proxy_description=selected_proxy_description,
        source_department=source_department,
        source_description=source_description,
        source_canonical_description=(
            source_row.canonical_description if source_row is not None else None
        ),
        document_name=document_name,
        department=source_department,
        description=source_description,
        proxy=match_result.selected_proxy,
        proxy_description=selected_proxy_description,
        rg=rg_value,
        gen_id=gen_id_value,
        pair_pack=_resolve_pair_pack(source_row),
        january=month_amounts["january"],
        february=month_amounts["february"],
        march=month_amounts["march"],
        april=month_amounts["april"],
        may=month_amounts["may"],
        june=month_amounts["june"],
        july=month_amounts["july"],
        august=month_amounts["august"],
        september=month_amounts["september"],
        october=month_amounts["october"],
        november=month_amounts["november"],
        december=month_amounts["december"],
        january_adj=adjusted_month_amounts["january"],
        february_adj=adjusted_month_amounts["february"],
        march_adj=adjusted_month_amounts["march"],
        april_adj=adjusted_month_amounts["april"],
        may_adj=adjusted_month_amounts["may"],
        june_adj=adjusted_month_amounts["june"],
        july_adj=adjusted_month_amounts["july"],
        august_adj=adjusted_month_amounts["august"],
        september_adj=adjusted_month_amounts["september"],
        october_adj=adjusted_month_amounts["october"],
        november_adj=adjusted_month_amounts["november"],
        december_adj=adjusted_month_amounts["december"],
        total=total,
        adj_total=adj_total,
        top_candidates=[_map_candidate(candidate) for candidate in top_candidates],
        exception_reason=exception_row.reason if exception_row is not None else None,
        failure_stage=exception_row.failure_stage if exception_row is not None else None,
        diagnostic_summary=exception_row.diagnostic_summary if exception_row is not None else None,
        retrieval_level=exception_row.retrieval_level if exception_row is not None else None,
        retrieval_path=exception_row.retrieval_path if exception_row is not None else None,
        retrieval_candidate_count=(
            exception_row.retrieval_candidate_count if exception_row is not None else None
        ),
        retrieval_diagnostics=(
            dict(exception_row.retrieval_diagnostics) if exception_row is not None else {}
        ),
        period_amount_records=_period_amount_records(source_row),
    )


def _build_exception_only_needs_approval_row(
    exception_row: ExceptionRow,
    source_row: ParsedSourceRow | None,
    *,
    document_name: str | None,
) -> NeedsApprovalRowResponse:
    month_amounts = _month_amounts(source_row)
    adjusted_month_amounts = _adjusted_month_amounts(source_row, month_amounts)
    total = _resolve_total(source_row, month_amounts)
    adj_total = _resolve_adj_total(source_row, adjusted_month_amounts, total)
    source_department = source_row.dept_id if source_row is not None else None
    source_description = source_row.raw_description if source_row is not None else None

    return NeedsApprovalRowResponse(
        row_id=exception_row.row_id,
        status=exception_row.match_status,
        approval_status="unapproved",
        decision_stage=None,
        reason=exception_row.reason,
        match_reason=exception_row.reason,
        confidence=None,
        selected_proxy_id=None,
        selected_proxy_code=None,
        selected_proxy_description=None,
        source_department=source_department,
        source_description=source_description,
        source_canonical_description=(
            source_row.canonical_description if source_row is not None else None
        ),
        document_name=document_name,
        department=source_department,
        description=source_description,
        proxy=None,
        proxy_description=None,
        rg=None,
        gen_id=None,
        pair_pack=_resolve_pair_pack(source_row),
        january=month_amounts["january"],
        february=month_amounts["february"],
        march=month_amounts["march"],
        april=month_amounts["april"],
        may=month_amounts["may"],
        june=month_amounts["june"],
        july=month_amounts["july"],
        august=month_amounts["august"],
        september=month_amounts["september"],
        october=month_amounts["october"],
        november=month_amounts["november"],
        december=month_amounts["december"],
        january_adj=adjusted_month_amounts["january"],
        february_adj=adjusted_month_amounts["february"],
        march_adj=adjusted_month_amounts["march"],
        april_adj=adjusted_month_amounts["april"],
        may_adj=adjusted_month_amounts["may"],
        june_adj=adjusted_month_amounts["june"],
        july_adj=adjusted_month_amounts["july"],
        august_adj=adjusted_month_amounts["august"],
        september_adj=adjusted_month_amounts["september"],
        october_adj=adjusted_month_amounts["october"],
        november_adj=adjusted_month_amounts["november"],
        december_adj=adjusted_month_amounts["december"],
        total=total,
        adj_total=adj_total,
        top_candidates=[_map_candidate(candidate) for candidate in exception_row.top_candidates],
        exception_reason=exception_row.reason,
        failure_stage=exception_row.failure_stage,
        diagnostic_summary=exception_row.diagnostic_summary,
        retrieval_level=exception_row.retrieval_level,
        retrieval_path=exception_row.retrieval_path,
        retrieval_candidate_count=exception_row.retrieval_candidate_count,
        retrieval_diagnostics=dict(exception_row.retrieval_diagnostics),
        period_amount_records=_period_amount_records(source_row),
    )


def map_process_response(
    *,
    result: PipelineRunResult,
    file_path: str,
    mode: ProcessingMode,
) -> ProcessResponse:
    errors = [_map_pipeline_error(error) for error in result.errors]
    status = "success" if not errors else "partial_success"

    if mode == ProcessingMode.parse_only:
        return ProcessResponse(
            status=status,
            file_path=file_path,
            mode=mode,
            summary=_build_summary(result, approved_count=0, needs_approval_count=0),
            approved_rows=[],
            needs_approval_rows=[],
            errors=errors,
        )

    source_lookup = {row.row_id: row for row in result.source_rows}
    proxy_lookup = {proxy.proxy_id: proxy for proxy in result.proxy_items}
    exception_lookup = {row.row_id: row for row in result.exception_rows}
    document_name = Path(file_path).name if file_path else None

    approved_rows: list[ApprovedRowResponse] = []
    needs_approval_rows: list[NeedsApprovalRowResponse] = []
    needs_approval_ids: set[str] = set()

    for match_result in result.match_results:
        source_row = source_lookup.get(match_result.row_id)
        exception_row = exception_lookup.get(match_result.row_id)
        selected_proxy = (
            proxy_lookup.get(match_result.selected_proxy)
            if match_result.selected_proxy is not None
            else None
        )

        if _is_approved_match(match_result, exception_row):
            approved_rows.append(
                _build_approved_row(
                    match_result,
                    source_row,
                    selected_proxy,
                    document_name=document_name,
                )
            )
            continue

        needs_approval_rows.append(
            _build_needs_approval_row(
                match_result=match_result,
                source_row=source_row,
                exception_row=exception_row,
                proxy_item=selected_proxy,
                document_name=document_name,
            )
        )
        needs_approval_ids.add(match_result.row_id)

    for exception_row in result.exception_rows:
        if exception_row.row_id in needs_approval_ids:
            continue

        source_row = source_lookup.get(exception_row.row_id)
        needs_approval_rows.append(
            _build_exception_only_needs_approval_row(
                exception_row=exception_row,
                source_row=source_row,
                document_name=document_name,
            )
        )
        needs_approval_ids.add(exception_row.row_id)

    approved_rows.sort(key=lambda row: row.row_id)
    needs_approval_rows.sort(key=lambda row: row.row_id)

    return ProcessResponse(
        status=status,
        file_path=file_path,
        mode=mode,
        summary=_build_summary(
            result,
            approved_count=len(approved_rows),
            needs_approval_count=len(needs_approval_rows),
        ),
        approved_rows=approved_rows,
        needs_approval_rows=needs_approval_rows,
        errors=errors,
    )
