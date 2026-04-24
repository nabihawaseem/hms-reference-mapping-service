from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from api_service.schemas import (
    BatchMapResponse,
    HealthResponse,
    MapBatchRequest,
    MapRequest,
    MapResponse,
)
from mapping_core.service import MappingInputError, map_batch, map_single_description

router = APIRouter(prefix="/v1", tags=["v1"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.post("/map", response_model=MapResponse)
def map_description(payload: MapRequest) -> MapResponse:
    try:
        mapped_result = map_single_description(payload.description)
    except MappingInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_description",
                "message": str(exc),
            },
        ) from exc

    return MapResponse.model_validate(mapped_result)


@router.post("/map-batch", response_model=list[BatchMapResponse])
def map_descriptions_batch(payload: MapBatchRequest) -> list[BatchMapResponse]:
    batch_rows = [
        {
            "id": row.id,
            "description": row.description,
        }
        for row in payload.rows
    ]

    try:
        mapped_results = map_batch(batch_rows)
    except MappingInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_batch_payload",
                "message": str(exc),
            },
        ) from exc

    return [BatchMapResponse.model_validate(mapped_row) for mapped_row in mapped_results]
