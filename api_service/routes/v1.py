from __future__ import annotations

from fastapi import APIRouter, Depends

from api_service.auth import require_bearer_token
from api_service.schemas import (
    HealthResponse,
    ProcessFolderRequest,
    ProcessFolderResponse,
    ProcessRequest,
    ProcessResponse,
)
from api_service.service import process_pipeline_folder_request, process_pipeline_request

router = APIRouter(prefix="/v1", tags=["v1"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.post("/process", response_model=ProcessResponse, dependencies=[Depends(require_bearer_token)])
def process(payload: ProcessRequest) -> ProcessResponse:
    return process_pipeline_request(payload)


@router.post(
    "/process-folder",
    response_model=ProcessFolderResponse,
    dependencies=[Depends(require_bearer_token)],
)
def process_folder(payload: ProcessFolderRequest) -> ProcessFolderResponse:
    return process_pipeline_folder_request(payload)
