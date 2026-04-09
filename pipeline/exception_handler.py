from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from models.match_models import MatchCandidate, MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.candidate_retriever import (
    CandidateRetrievalResult,
    ProxyCandidateIndex,
    build_proxy_candidate_index,
    retrieve_candidates_for_source,
)
from utils.decorators import log_step, time_execution
from utils.logger import get_logger

logger = get_logger(__name__)
_SOFT_PROXY_ONLY_AUDIENCE_CONFLICT_PREFIX = "family_conflict:proxy_only_audience:"
_DEFAULT_CLEAR_WINNER_MIN_GAP = 0.08


class PipelineError(BaseModel):
    error_type: str
    message: str
    context: dict[str, str] = Field(default_factory=dict)


class ExceptionRow(BaseModel):
    row_id: str
    description: str
    top_candidates: list[MatchCandidate] = Field(default_factory=list)
    reason: str
    match_status: str
    failure_stage: str
    diagnostic_summary: str
    family_signature: str | None = None
    identity_tokens: list[str] = Field(default_factory=list)
    retrieval_level: int | None = None
    retrieval_path: str | None = None
    retrieval_candidate_count: int = 0
    retrieval_diagnostics: dict[str, Any] = Field(default_factory=dict)


def capture_exception(
    exc: Exception,
    context: dict[str, str] | None = None,
) -> PipelineError:
    """Normalize exceptions into a small structured payload."""
    error = PipelineError(
        error_type=exc.__class__.__name__,
        message=str(exc),
        context=context or {},
    )
    logger.exception("Captured pipeline exception: %s", error.message)
    return error


def _has_conflicting_attributes(match_result: MatchResult) -> bool:
    if match_result.selected_proxy is not None:
        selected_candidate = next(
            (
                candidate
                for candidate in match_result.top_candidates
                if candidate.proxy_id == match_result.selected_proxy
            ),
            None,
        )
        if selected_candidate is not None:
            return bool(selected_candidate.conflicting_attributes)

    return any(candidate.conflicting_attributes for candidate in match_result.top_candidates)


def _selected_candidate(match_result: MatchResult) -> MatchCandidate | None:
    if match_result.selected_proxy is None:
        return None

    return next(
        (
            candidate
            for candidate in match_result.top_candidates
            if candidate.proxy_id == match_result.selected_proxy
        ),
        None,
    )


def _is_soft_proxy_only_audience_conflict(conflicts: list[str]) -> bool:
    if not conflicts:
        return False
    return all(
        str(conflict).startswith(_SOFT_PROXY_ONLY_AUDIENCE_CONFLICT_PREFIX)
        for conflict in conflicts
    )


def _is_clear_winner(match_result: MatchResult, selected_candidate: MatchCandidate) -> bool:
    if not match_result.top_candidates:
        return False
    if match_result.top_candidates[0].proxy_id != selected_candidate.proxy_id:
        return False
    if match_result.debug_fields.get("top_score_tied") is True:
        return False

    if (
        match_result.debug_fields.get("auto_selected_by_high_score_rule")
        or match_result.debug_fields.get("auto_selected_by_gap_rule")
        or match_result.debug_fields.get("auto_selected_by_single_candidate_rule")
    ):
        return True

    if len(match_result.top_candidates) == 1:
        return True

    min_gap_raw = match_result.debug_fields.get(
        "gap_autoselect_min_gap",
        _DEFAULT_CLEAR_WINNER_MIN_GAP,
    )
    try:
        min_gap = float(min_gap_raw)
    except (TypeError, ValueError):
        min_gap = _DEFAULT_CLEAR_WINNER_MIN_GAP

    if match_result.score_gap is None:
        return False
    return match_result.score_gap >= min_gap


def _should_treat_conflicts_as_soft(
    match_result: MatchResult,
    source_row: ParsedSourceRow | None,
) -> bool:
    if match_result.status != "matched":
        return False
    if source_row is None:
        return False
    if source_row.segment:
        return False

    selected_candidate = _selected_candidate(match_result)
    if selected_candidate is None:
        return False
    if not _is_soft_proxy_only_audience_conflict(selected_candidate.conflicting_attributes):
        return False
    return _is_clear_winner(match_result, selected_candidate)


def _compact_retrieval_diagnostics(
    retrieval_result: CandidateRetrievalResult | None,
) -> dict[str, Any]:
    if retrieval_result is None:
        return {}

    diagnostics = retrieval_result.diagnostics
    compact: dict[str, Any] = {}
    for key in (
        "level1_hits",
        "structured_filters",
        "structured_hit_counts",
        "level3_retrieval_key_hits",
        "level3_identity_token_hits",
        "level3_retrieval_key_matches",
        "level3_identity_token_matches",
        "selected_candidate_count",
    ):
        if key in diagnostics:
            compact[key] = diagnostics[key]
    return compact


def _classify_failure(
    source_row: ParsedSourceRow | None,
    match_result: MatchResult,
    has_conflicts: bool,
    retrieval_result: CandidateRetrievalResult | None,
) -> tuple[str, str]:
    if has_conflicts:
        return (
            "conflicting_attributes",
            "Conflicting attributes detected in top candidates.",
        )

    if source_row is None:
        return ("weak_parsing", "Source row context was unavailable for diagnostics.")

    if not source_row.family_signature and not source_row.identity_tokens:
        return (
            "weak_parsing",
            "Weak parsing signal: family signature and identity tokens are missing.",
        )

    if retrieval_result is not None and retrieval_result.retrieval_path == "no_candidates":
        return (
            "no_retrieved_family_candidates",
            "No focused family/structured/token candidates were retrieved.",
        )

    if match_result.status == "review":
        if len(match_result.top_candidates) >= 2:
            gap = round(
                match_result.top_candidates[0].score - match_result.top_candidates[1].score,
                4,
            )
            return (
                "ambiguous_ranking",
                f"Top candidates require review; score gap is {gap}.",
            )
        return ("ambiguous_ranking", "Candidate ranking is not decisive and requires review.")

    return ("ambiguous_ranking", "Retrieved candidates did not reach a confident match outcome.")


@time_execution
@log_step
def handle_exception_rows(
    source_rows: list[ParsedSourceRow],
    match_results: list[MatchResult],
    proxy_items: list[ProxyItem] | None = None,
) -> list[ExceptionRow]:
    """Collect rows that require manual review or were not matched."""
    source_lookup = {row.row_id: row for row in source_rows}
    candidate_index: ProxyCandidateIndex | None = None
    if proxy_items:
        candidate_index = build_proxy_candidate_index(proxy_items)

    exception_rows: list[ExceptionRow] = []

    for match_result in match_results:
        source_row = source_lookup.get(match_result.row_id)
        has_conflicts = _has_conflicting_attributes(match_result)
        if has_conflicts and _should_treat_conflicts_as_soft(match_result, source_row):
            has_conflicts = False
        if match_result.status == "matched" and not has_conflicts:
            continue

        retrieval_result: CandidateRetrievalResult | None = None
        if source_row is not None and candidate_index is not None:
            retrieval_result = retrieve_candidates_for_source(source_row, candidate_index)

        reason = match_result.reason
        if has_conflicts:
            conflict_scope = (
                "selected candidate"
                if match_result.selected_proxy is not None
                else "top candidates"
            )
            reason = f"{reason} Conflicting attributes detected in {conflict_scope}."
        failure_stage, diagnostic_summary = _classify_failure(
            source_row=source_row,
            match_result=match_result,
            has_conflicts=has_conflicts,
            retrieval_result=retrieval_result,
        )

        exception_rows.append(
            ExceptionRow(
                row_id=match_result.row_id,
                description=source_row.raw_description if source_row else "",
                top_candidates=match_result.top_candidates,
                reason=reason,
                match_status=match_result.status,
                failure_stage=failure_stage,
                diagnostic_summary=diagnostic_summary,
                family_signature=source_row.family_signature if source_row else None,
                identity_tokens=list(source_row.identity_tokens) if source_row else [],
                retrieval_level=retrieval_result.retrieval_level if retrieval_result else None,
                retrieval_path=retrieval_result.retrieval_path if retrieval_result else None,
                retrieval_candidate_count=len(retrieval_result.candidates) if retrieval_result else 0,
                retrieval_diagnostics=_compact_retrieval_diagnostics(retrieval_result),
            )
        )

    return exception_rows
