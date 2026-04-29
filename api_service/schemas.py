from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "ok"


class MapRequest(BaseModel):
    description: str = Field(..., min_length=1)


class BatchMapRowRequest(BaseModel):
    id: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)


class MapBatchRequest(BaseModel):
    rows: list[BatchMapRowRequest] = Field(default_factory=list)


class BestMatchResponse(BaseModel):
    proxy_code: str | None = None
    proxy_description: str | None = None
    confidence: float | None = None
    decision_stage: str | None = None


class TopCandidateResponse(BaseModel):
    proxy_id: int
    proxy_code: str
    proxy_description: str | None = None
    score: float


class MapResponse(BaseModel):
    input_description: str
    normalized_description: str
    status: str
    best_match: BestMatchResponse
    top_candidates: list[TopCandidateResponse] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class BatchMapResponse(MapResponse):
    id: str
