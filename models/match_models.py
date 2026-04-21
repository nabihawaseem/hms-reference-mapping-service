from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class MatchCandidate(BaseModel):
    row_id: str
    proxy_id: int
    score: float
    rank: int
    matched_attributes: list[str] = Field(default_factory=list)
    missing_attributes: list[str] = Field(default_factory=list)
    conflicting_attributes: list[str] = Field(default_factory=list)


class MatchResult(BaseModel):
    row_id: str
    status: str
    decision_stage: str = "unknown"
    match_type: str = "unknown"
    selected_proxy: int | None = None
    confidence: float
    score_gap: float | None = None
    reason: str
    top_candidates: list[MatchCandidate] = Field(default_factory=list)
    gen_id: int | None = None
    ndl_id: int | None = None
    ndl_desc: str | None = None
    prodcatg_id: int | None = None
    gen_ids: list[int] = Field(default_factory=list)
    ndl_ids: list[int] = Field(default_factory=list)
    ndl_descs: list[str] = Field(default_factory=list)
    prodcatg_ids: list[int] = Field(default_factory=list)
    enrichment_attempted: bool = False
    enrichment_status: str = "not_attempted"
    enrichment_pxitem_code: str | None = None
    debug_fields: dict[str, Any] = Field(default_factory=dict)


class ReviewedMatch(MatchResult):
    original_status: str | None = None
    review_action: str = "system"
    review_status: str = "pending"
    review_notes: str | None = None


_UNSET = object()


def reviewed_match_from_result(
    match_result: MatchResult,
    *,
    status: str | None = None,
    selected_proxy: int | None | object = _UNSET,
    confidence: float | None = None,
    reason: str | None = None,
    review_action: str = "system",
    review_status: str | None = None,
    review_notes: str | None = None,
) -> ReviewedMatch:
    resolved_status = status if status is not None else match_result.status
    resolved_review_status = review_status
    if resolved_review_status is None:
        resolved_review_status = (
            "system"
            if review_action == "system" and resolved_status == "matched"
            else "pending"
        )

    payload = match_result.model_dump(mode="python")
    payload.update(
        {
            "status": resolved_status,
            "selected_proxy": (
                match_result.selected_proxy
                if selected_proxy is _UNSET
                else selected_proxy
            ),
            "confidence": confidence if confidence is not None else match_result.confidence,
            "reason": reason if reason is not None else match_result.reason,
            "original_status": match_result.status,
            "review_action": review_action,
            "review_status": resolved_review_status,
            "review_notes": review_notes,
        }
    )
    return ReviewedMatch.model_validate(payload)
