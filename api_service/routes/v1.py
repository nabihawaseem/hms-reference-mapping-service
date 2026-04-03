from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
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
    process_pipeline_server_file_request,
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


def _parse_process_json_payload(raw_payload: object) -> ProcessRequest:
    if not isinstance(raw_payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_json_body",
                "message": "JSON body must be an object containing file_path.",
                "context": {},
            },
        )

    if "file_path" not in raw_payload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "missing_file_path",
                "message": "JSON body must include file_path.",
                "context": {},
            },
        )

    raw_file_path = raw_payload.get("file_path")
    if not isinstance(raw_file_path, str):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_file_path",
                "message": "file_path must be a string.",
                "context": {
                    "received_type": type(raw_file_path).__name__,
                },
            },
        )
    if not raw_file_path.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_file_path",
                "message": "file_path must not be empty or whitespace.",
                "context": {},
            },
        )

    mode = _parse_processing_mode(raw_payload.get("mode"))
    return ProcessRequest(file_path=raw_file_path, mode=mode)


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

    payload = _parse_process_json_payload(raw_payload)
    return process_pipeline_server_file_request(payload)


@router.post(
    "/process-folder",
    response_model=ProcessFolderResponse,
    dependencies=[Depends(require_bearer_token)],
)
def process_folder(payload: ProcessFolderRequest) -> ProcessFolderResponse:
    return process_pipeline_folder_request(payload)
