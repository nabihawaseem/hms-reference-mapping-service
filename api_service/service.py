from __future__ import annotations

import logging
from pathlib import Path
from time import perf_counter
from typing import Any, NoReturn

from fastapi import HTTPException, status

from run_pipeline import PipelineRunResult, run, run_parse_only

from .mapper import map_process_response
from .schemas import ProcessRequest, ProcessResponse, ProcessingMode

logger = logging.getLogger(__name__)


def _error_detail(
    *,
    error_code: str,
    message: str,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "error_code": error_code,
        "message": message,
        "context": context or {},
    }


def _raise_http_error(
    *,
    status_code: int,
    error_code: str,
    message: str,
    context: dict[str, Any] | None = None,
) -> NoReturn:
    raise HTTPException(
        status_code=status_code,
        detail=_error_detail(
            error_code=error_code,
            message=message,
            context=context,
        ),
    )


def _validate_file_path(file_path: str) -> Path:
    cleaned_path = str(file_path).strip()
    if not cleaned_path:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_file_path",
            message="file_path must not be empty or whitespace.",
        )

    try:
        path = Path(cleaned_path).expanduser()
    except (TypeError, ValueError, OSError) as exc:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_file_path",
            message="Invalid file_path.",
            context={"file_path": cleaned_path, "exception_type": exc.__class__.__name__},
        )

    if path.suffix.lower() != ".pdf":
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="unsupported_file_type",
            message="Only PDF input is supported.",
            context={"file_path": str(path)},
        )

    if not path.exists():
        _raise_http_error(
            status_code=status.HTTP_404_NOT_FOUND,
            error_code="file_not_found",
            message="File not found.",
            context={"file_path": str(path)},
        )

    if not path.is_file():
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_file_path",
            message="Invalid file_path (not a file).",
            context={"file_path": str(path)},
        )

    try:
        with path.open("rb"):
            pass
    except OSError as exc:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="file_unreadable",
            message="File exists but is not readable.",
            context={"file_path": str(path), "exception_type": exc.__class__.__name__},
        )

    return path


def _execute_pipeline(path: Path, mode: ProcessingMode) -> PipelineRunResult:
    try:
        if mode == ProcessingMode.full:
            return run(path)
        if mode == ProcessingMode.parse_only:
            return run_parse_only(path)
    except Exception as exc:
        _raise_http_error(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error_code="pipeline_runtime_failure",
            message="Unexpected runtime failure during pipeline execution.",
            context={"exception_type": exc.__class__.__name__},
        )

    _raise_http_error(
        status_code=status.HTTP_400_BAD_REQUEST,
        error_code="invalid_mode",
        message="Invalid mode.",
        context={"mode": str(mode)},
    )


def process_pipeline_request(payload: ProcessRequest) -> ProcessResponse:
    started_at = perf_counter()
    requested_mode = payload.mode.value if hasattr(payload.mode, "value") else str(payload.mode)
    requested_file_path = str(payload.file_path)

    logger.info(
        "process.start file_path=%s mode=%s",
        requested_file_path,
        requested_mode,
    )

    try:
        path = _validate_file_path(payload.file_path)
        result = _execute_pipeline(path, payload.mode)

        try:
            resolved_file_path = str(path.resolve())
        except OSError:
            resolved_file_path = str(path)

        response = map_process_response(
            result=result,
            file_path=resolved_file_path,
            mode=payload.mode,
        )
        duration_ms = int((perf_counter() - started_at) * 1000)
        error_summary = "; ".join(
            f"{error.error_type}:{error.message}" for error in response.errors[:3]
        )
        if len(response.errors) > 3:
            error_summary = f"{error_summary}; ..."

        logger.info(
            "process.end file_path=%s mode=%s status=%s approved_rows=%d needs_approval_rows=%d "
            "duration_ms=%d errors=%s",
            resolved_file_path,
            requested_mode,
            response.status,
            len(response.approved_rows),
            len(response.needs_approval_rows),
            duration_ms,
            error_summary or "none",
        )
        return response
    except HTTPException as exc:
        duration_ms = int((perf_counter() - started_at) * 1000)
        logger.warning(
            "process.fail file_path=%s mode=%s http_status=%d duration_ms=%d detail=%s",
            requested_file_path,
            requested_mode,
            exc.status_code,
            duration_ms,
            exc.detail,
        )
        raise
    except Exception as exc:
        duration_ms = int((perf_counter() - started_at) * 1000)
        logger.exception(
            "process.fail_unhandled file_path=%s mode=%s duration_ms=%d exception_type=%s",
            requested_file_path,
            requested_mode,
            duration_ms,
            exc.__class__.__name__,
        )
        _raise_http_error(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error_code="internal_service_error",
            message="Unexpected internal service error.",
            context={"exception_type": exc.__class__.__name__},
        )
