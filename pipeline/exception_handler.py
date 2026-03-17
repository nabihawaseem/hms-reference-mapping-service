from __future__ import annotations

from pydantic import BaseModel, Field

from models.match_models import MatchCandidate, MatchResult
from models.source_models import ParsedSourceRow
from utils.decorators import log_step, time_execution
from utils.logger import get_logger

logger = get_logger(__name__)


class PipelineError(BaseModel):
    error_type: str
    message: str
    context: dict[str, str] = Field(default_factory=dict)


class ExceptionRow(BaseModel):
    row_id: str
    description: str
    top_candidates: list[MatchCandidate] = Field(default_factory=list)
    reason: str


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
    return any(candidate.conflicting_attributes for candidate in match_result.top_candidates)


@time_execution
@log_step
def handle_exception_rows(
    source_rows: list[ParsedSourceRow],
    match_results: list[MatchResult],
) -> list[ExceptionRow]:
    """Collect rows that require manual review or were not matched."""
    source_lookup = {row.row_id: row for row in source_rows}
    exception_rows: list[ExceptionRow] = []

    for match_result in match_results:
        has_conflicts = _has_conflicting_attributes(match_result)
        if match_result.status == "matched" and not has_conflicts:
            continue

        source_row = source_lookup.get(match_result.row_id)
        reason = match_result.reason
        if has_conflicts:
            reason = f"{reason} Conflicting attributes detected in top candidates."

        exception_rows.append(
            ExceptionRow(
                row_id=match_result.row_id,
                description=source_row.raw_description if source_row else "",
                top_candidates=match_result.top_candidates,
                reason=reason,
            )
        )

    return exception_rows
