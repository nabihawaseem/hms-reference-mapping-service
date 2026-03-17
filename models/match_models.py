from __future__ import annotations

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
    selected_proxy: int | None = None
    confidence: float
    score_gap: float | None = None
    reason: str
    top_candidates: list[MatchCandidate] = Field(default_factory=list)


class ReviewedMatch(MatchResult):
    original_status: str | None = None
    review_action: str = "system"
    review_status: str = "pending"
    review_notes: str | None = None
