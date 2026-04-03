from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.datastructures import UploadFile as StarletteUploadFile

from api_service.auth import require_bearer_token
from api_service.schemas import (
    HealthResponse,
    N8NProcessResponse,
    ProcessFolderRequest,
    ProcessFolderResponse,
    ProcessRequest,
    ProcessResponse,
    ProcessingMode,
)
from api_service.service import (
    process_pipeline_folder_request,
    process_pipeline_request,
    process_pipeline_upload_request,
)

router = APIRouter(prefix="/v1", tags=["v1"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


def _parse_processing_mode(raw_value: object) -> ProcessingMode:
    value = str(raw_value).strip() if raw_value is not None else ProcessingMode.full.value
    if not value:
        return ProcessingMode.full

    try:
        return ProcessingMode(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_mode",
                "message": "Invalid mode. Allowed values: full, parse_only.",
                "context": {"mode": value},
            },
        ) from exc


@router.post(
    "/process",
    response_model=ProcessResponse | N8NProcessResponse,
    dependencies=[Depends(require_bearer_token)],
)
async def process(request: Request) -> ProcessResponse | N8NProcessResponse:
    content_type = (request.headers.get("content-type") or "").lower()

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        raw_file = form.get("file")
        if not isinstance(raw_file, StarletteUploadFile):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error_code": "missing_file",
                    "message": "multipart/form-data must include a file field named 'file'.",
                    "context": {},
                },
            )

        mode = _parse_processing_mode(form.get("mode"))
        return process_pipeline_upload_request(upload_file=raw_file, mode=mode)

    try:
        raw_payload = await request.json()
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_json_body",
                "message": "Request body must be valid JSON or multipart/form-data.",
                "context": {"exception_type": exc.__class__.__name__},
            },
        ) from exc

    try:
        payload = ProcessRequest.model_validate(raw_payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc

    return process_pipeline_request(payload)


@router.post(
    "/process-folder",
    response_model=ProcessFolderResponse,
    dependencies=[Depends(require_bearer_token)],
)
def process_folder(payload: ProcessFolderRequest) -> ProcessFolderResponse:
    return process_pipeline_folder_request(payload)
