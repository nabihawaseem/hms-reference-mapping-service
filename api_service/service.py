from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path
from time import perf_counter
from typing import Any, NoReturn

from fastapi import HTTPException, status
from starlette.datastructures import UploadFile as StarletteUploadFile

from run_pipeline import PipelineRunResult, run, run_parse_only

from .mapper import map_process_response
from .schemas import (
    N8NMatchedRow,
    N8NProcessResponse,
    N8NUnmatchedRow,
    ProcessError,
    ProcessFolderFileResult,
    ProcessFolderRequest,
    ProcessFolderResponse,
    ProcessRequest,
    ProcessResponse,
    ProcessSummary,
    ProcessingMode,
)

logger = logging.getLogger(__name__)
_SUMMARY_FIELDS = (
    "source_rows",
    "proxy_items",
    "matched_rows",
    "review_rows",
    "no_match_rows",
    "exception_rows",
    "ro_payloads",
    "approved_rows",
    "needs_approval_rows",
)
_ALLOWED_DOWNLOADS_BASE_DIR = Path(
    "/data/project_files/PDS/Expriments/outlook-mail-service/downloads"
)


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


def _validate_file_path(
    file_path: str,
    *,
    require_absolute_path: bool = False,
    allowed_base_dir: Path | None = None,
) -> Path:
    cleaned_path = str(file_path).strip()
    if not cleaned_path:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_file_path",
            message="file_path must not be empty or whitespace.",
        )

    try:
        path = Path(cleaned_path)
    except (TypeError, ValueError, OSError) as exc:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_file_path",
            message="Invalid file_path.",
            context={"file_path": cleaned_path, "exception_type": exc.__class__.__name__},
        )

    if not require_absolute_path:
        path = path.expanduser()

    if require_absolute_path and not path.is_absolute():
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_file_path",
            message="file_path must be an absolute path.",
            context={"file_path": str(path)},
        )

    if path.suffix.lower() != ".pdf":
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="unsupported_file_type",
            message="Only PDF input is supported.",
            context={"file_path": str(path)},
        )

    resolved_path = path
    if allowed_base_dir is not None:
        try:
            resolved_base_dir = allowed_base_dir.resolve(strict=False)
            resolved_path = path.resolve(strict=False)
        except OSError as exc:
            _raise_http_error(
                status_code=status.HTTP_400_BAD_REQUEST,
                error_code="invalid_file_path",
                message="Invalid file_path.",
                context={"file_path": str(path), "exception_type": exc.__class__.__name__},
            )

        try:
            resolved_path.relative_to(resolved_base_dir)
        except ValueError:
            _raise_http_error(
                status_code=status.HTTP_400_BAD_REQUEST,
                error_code="path_outside_allowed_directory",
                message="file_path must be under the allowed downloads directory.",
                context={
                    "file_path": str(path),
                    "resolved_file_path": str(resolved_path),
                    "allowed_base_dir": str(resolved_base_dir),
                },
            )

    if not resolved_path.exists():
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="file_not_found",
            message="File does not exist.",
            context={"file_path": str(resolved_path)},
        )

    if not resolved_path.is_file():
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_file_path",
            message="file_path must point to a regular file.",
            context={"file_path": str(resolved_path)},
        )

    try:
        with resolved_path.open("rb"):
            pass
    except OSError as exc:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="file_unreadable",
            message="File exists but is not readable.",
            context={"file_path": str(resolved_path), "exception_type": exc.__class__.__name__},
        )

    return resolved_path


def _validate_input_folder(input_folder: str) -> Path:
    cleaned_path = str(input_folder).strip()
    if not cleaned_path:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_input_folder",
            message="input_folder must not be empty or whitespace.",
        )

    try:
        path = Path(cleaned_path).expanduser()
    except (TypeError, ValueError, OSError) as exc:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_input_folder",
            message="Invalid input_folder.",
            context={"input_folder": cleaned_path, "exception_type": exc.__class__.__name__},
        )

    if not path.exists():
        _raise_http_error(
            status_code=status.HTTP_404_NOT_FOUND,
            error_code="folder_not_found",
            message="Input folder not found.",
            context={"input_folder": str(path)},
        )

    if not path.is_dir():
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="invalid_input_folder",
            message="Invalid input_folder (not a directory).",
            context={"input_folder": str(path)},
        )

    return path


def _resolve_path(path: Path) -> str:
    try:
        return str(path.resolve())
    except OSError:
        return str(path)


def _list_pdf_files(input_folder: Path) -> list[Path]:
    try:
        pdf_files = sorted(
            (
                path
                for path in input_folder.iterdir()
                if path.is_file() and path.suffix.lower() == ".pdf"
            ),
            key=lambda path: path.name.lower(),
        )
    except OSError as exc:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="folder_unreadable",
            message="Input folder exists but cannot be scanned.",
            context={"input_folder": str(input_folder), "exception_type": exc.__class__.__name__},
        )

    if not pdf_files:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="no_pdf_files_found",
            message="No PDF files found in input_folder.",
            context={"input_folder": str(input_folder)},
        )

    return pdf_files


def _normalize_error_context(raw_context: Any) -> dict[str, str]:
    if not isinstance(raw_context, dict):
        return {}
    return {str(key): str(value) for key, value in raw_context.items()}


def _build_file_failure_result(file_path: str, exc: HTTPException) -> ProcessFolderFileResult:
    error_type = f"http_{exc.status_code}_error"
    message = "File processing failed."
    context: dict[str, str] = {"http_status": str(exc.status_code)}

    if isinstance(exc.detail, dict):
        detail = exc.detail
        error_type = str(detail.get("error_code", error_type))
        message = str(detail.get("message", message))
        context.update(_normalize_error_context(detail.get("context")))
    elif exc.detail is not None:
        message = str(exc.detail)

    return ProcessFolderFileResult(
        file_path=file_path,
        status="failed",
        summary=ProcessSummary(),
        approved_rows=[],
        needs_approval_rows=[],
        errors=[ProcessError(error_type=error_type, message=message, context=context)],
    )


def _add_summary(total: ProcessSummary, item: ProcessSummary) -> None:
    for field_name in _SUMMARY_FIELDS:
        current_value = getattr(total, field_name)
        item_value = getattr(item, field_name)
        setattr(total, field_name, int(current_value) + int(item_value))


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


def _validate_uploaded_pdf(upload_file: StarletteUploadFile) -> str:
    raw_name = str(upload_file.filename or "").strip()
    file_name = Path(raw_name).name if raw_name else ""
    content_type = str(upload_file.content_type or "").strip().lower()

    has_pdf_extension = file_name.lower().endswith(".pdf")
    has_pdf_content_type = content_type in {"application/pdf", "application/x-pdf"}
    if not has_pdf_extension and not has_pdf_content_type:
        _raise_http_error(
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="unsupported_file_type",
            message="Only PDF input is supported.",
            context={
                "file_name": file_name or "unknown",
                "content_type": content_type or "unknown",
            },
        )

    if not file_name:
        file_name = "uploaded.pdf"

    return file_name


def _persist_uploaded_pdf(upload_file: StarletteUploadFile) -> Path:
    try:
        upload_file.file.seek(0)
    except Exception:
        pass

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
            shutil.copyfileobj(upload_file.file, temp_file)
            temp_path = Path(temp_file.name)
    except OSError as exc:
        _raise_http_error(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error_code="upload_persist_failed",
            message="Failed to persist uploaded file for processing.",
            context={"exception_type": exc.__class__.__name__},
        )

    try:
        if temp_path.stat().st_size == 0:
            _raise_http_error(
                status_code=status.HTTP_400_BAD_REQUEST,
                error_code="empty_upload",
                message="Uploaded file is empty.",
            )
    except OSError as exc:
        _raise_http_error(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error_code="upload_persist_failed",
            message="Failed to inspect uploaded file after persistence.",
            context={"exception_type": exc.__class__.__name__},
        )

    return temp_path


def _cleanup_temp_file(path: Path | None) -> None:
    if path is None:
        return
    try:
        if path.exists():
            path.unlink()
    except OSError as exc:
        logger.warning(
            "process_upload.cleanup_failed temp_path=%s exception_type=%s",
            str(path),
            exc.__class__.__name__,
        )


def _resolve_source_row_text(*, row_id: str, source_description: str | None, source_canonical: str | None) -> str:
    if source_description and source_description.strip():
        return source_description
    if source_canonical and source_canonical.strip():
        return source_canonical
    return row_id


def _resolve_unmatched_reason(error_row: Any) -> str:
    for value in (
        getattr(error_row, "reason", None),
        getattr(error_row, "exception_reason", None),
        getattr(error_row, "diagnostic_summary", None),
        getattr(error_row, "failure_stage", None),
    ):
        if value and str(value).strip():
            return str(value)
    return "no confident match"


def _summarize_errors(errors: list[ProcessError]) -> str | None:
    if not errors:
        return None
    message = "; ".join(f"{error.error_type}: {error.message}" for error in errors[:3])
    if len(errors) > 3:
        message = f"{message}; ..."
    return message or "processing error"


def _map_n8n_response(*, file_name: str, response: ProcessResponse) -> N8NProcessResponse:
    matched_rows = [
        N8NMatchedRow(
            source_row=_resolve_source_row_text(
                row_id=approved_row.row_id,
                source_description=approved_row.source_description,
                source_canonical=approved_row.source_canonical_description,
            ),
            proxy_code=approved_row.selected_proxy_code,
            proxy_description=approved_row.selected_proxy_description,
            confidence=approved_row.confidence,
            pair_pack=approved_row.pair_pack,
            total_amount=approved_row.total,
            total_adj_amount=approved_row.adj_total,
            period_amount_records=list(approved_row.period_amount_records),
        )
        for approved_row in response.approved_rows
    ]
    unmatched_rows = [
        N8NUnmatchedRow(
            source_row=_resolve_source_row_text(
                row_id=needs_row.row_id,
                source_description=needs_row.source_description,
                source_canonical=needs_row.source_canonical_description,
            ),
            reason=_resolve_unmatched_reason(needs_row),
            pair_pack=needs_row.pair_pack,
            total_amount=needs_row.total,
            total_adj_amount=needs_row.adj_total,
            period_amount_records=list(needs_row.period_amount_records),
        )
        for needs_row in response.needs_approval_rows
    ]

    return N8NProcessResponse(
        file_name=file_name,
        matched_rows=matched_rows,
        unmatched_rows=unmatched_rows,
        error=_summarize_errors(response.errors),
    )


def process_pipeline_request(
    payload: ProcessRequest,
    *,
    require_absolute_path: bool = False,
    allowed_base_dir: Path | None = None,
) -> ProcessResponse:
    started_at = perf_counter()
    requested_mode = payload.mode.value if hasattr(payload.mode, "value") else str(payload.mode)
    requested_file_path = str(payload.file_path)

    logger.info(
        "process.start file_path=%s mode=%s",
        requested_file_path,
        requested_mode,
    )

    try:
        path = _validate_file_path(
            payload.file_path,
            require_absolute_path=require_absolute_path,
            allowed_base_dir=allowed_base_dir,
        )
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


def process_pipeline_server_file_request(payload: ProcessRequest) -> ProcessResponse:
    return process_pipeline_request(
        payload,
        require_absolute_path=True,
        allowed_base_dir=_ALLOWED_DOWNLOADS_BASE_DIR,
    )


def process_pipeline_upload_request(
    *,
    upload_file: StarletteUploadFile,
    mode: ProcessingMode,
) -> N8NProcessResponse:
    started_at = perf_counter()
    requested_mode = mode.value if hasattr(mode, "value") else str(mode)
    file_name = _validate_uploaded_pdf(upload_file)
    temp_path: Path | None = None

    logger.info(
        "process_upload.start file_name=%s mode=%s",
        file_name,
        requested_mode,
    )

    try:
        temp_path = _persist_uploaded_pdf(upload_file)
        process_response = process_pipeline_request(
            ProcessRequest(file_path=str(temp_path), mode=mode)
        )
        response = _map_n8n_response(file_name=file_name, response=process_response)

        duration_ms = int((perf_counter() - started_at) * 1000)
        logger.info(
            "process_upload.end file_name=%s mode=%s matched_rows=%d unmatched_rows=%d "
            "duration_ms=%d error=%s",
            file_name,
            requested_mode,
            len(response.matched_rows),
            len(response.unmatched_rows),
            duration_ms,
            response.error or "none",
        )
        return response
    except HTTPException as exc:
        duration_ms = int((perf_counter() - started_at) * 1000)
        logger.warning(
            "process_upload.fail file_name=%s mode=%s http_status=%d duration_ms=%d detail=%s",
            file_name,
            requested_mode,
            exc.status_code,
            duration_ms,
            exc.detail,
        )
        raise
    except Exception as exc:
        duration_ms = int((perf_counter() - started_at) * 1000)
        logger.exception(
            "process_upload.fail_unhandled file_name=%s mode=%s duration_ms=%d exception_type=%s",
            file_name,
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
    finally:
        _cleanup_temp_file(temp_path)


def process_pipeline_folder_request(payload: ProcessFolderRequest) -> ProcessFolderResponse:
    started_at = perf_counter()
    requested_mode = payload.mode.value if hasattr(payload.mode, "value") else str(payload.mode)
    requested_input_folder = str(payload.input_folder)

    logger.info(
        "process_folder.start input_folder=%s mode=%s",
        requested_input_folder,
        requested_mode,
    )

    try:
        input_folder_path = _validate_input_folder(payload.input_folder)
        pdf_files = _list_pdf_files(input_folder_path)
        resolved_folder_path = _resolve_path(input_folder_path)
        logger.info(
            "process_folder.files_found input_folder=%s total_files_found=%d",
            resolved_folder_path,
            len(pdf_files),
        )
        aggregate_summary = ProcessSummary()
        file_results: list[ProcessFolderFileResult] = []
        failed_count = 0

        for pdf_file in pdf_files:
            file_path = _resolve_path(pdf_file)
            try:
                single_file_response = process_pipeline_request(
                    ProcessRequest(file_path=str(pdf_file), mode=payload.mode)
                )
                file_result = ProcessFolderFileResult(
                    file_path=single_file_response.file_path,
                    status=single_file_response.status,
                    summary=single_file_response.summary,
                    approved_rows=single_file_response.approved_rows,
                    needs_approval_rows=single_file_response.needs_approval_rows,
                    errors=single_file_response.errors,
                )
            except HTTPException as exc:
                failed_count += 1
                logger.warning(
                    "process_folder.file_fail file_path=%s mode=%s http_status=%d detail=%s",
                    file_path,
                    requested_mode,
                    exc.status_code,
                    exc.detail,
                )
                file_result = _build_file_failure_result(file_path, exc)
            except Exception as exc:
                failed_count += 1
                logger.exception(
                    "process_folder.file_fail_unhandled file_path=%s mode=%s exception_type=%s",
                    file_path,
                    requested_mode,
                    exc.__class__.__name__,
                )
                file_result = ProcessFolderFileResult(
                    file_path=file_path,
                    status="failed",
                    summary=ProcessSummary(),
                    approved_rows=[],
                    needs_approval_rows=[],
                    errors=[
                        ProcessError(
                            error_type="internal_service_error",
                            message="Unexpected internal service error.",
                            context={"exception_type": exc.__class__.__name__},
                        )
                    ],
                )

            _add_summary(aggregate_summary, file_result.summary)
            file_results.append(file_result)

        total_files_found = len(pdf_files)
        total_files_processed = total_files_found - failed_count
        response = ProcessFolderResponse(
            status="success",
            input_folder=resolved_folder_path,
            mode=payload.mode,
            total_files_found=total_files_found,
            total_files_processed=total_files_processed,
            total_files_failed=failed_count,
            summary=aggregate_summary,
            files=file_results,
        )

        duration_ms = int((perf_counter() - started_at) * 1000)
        logger.info(
            "process_folder.end input_folder=%s mode=%s total_files_found=%d total_files_processed=%d "
            "total_files_failed=%d duration_ms=%d",
            resolved_folder_path,
            requested_mode,
            response.total_files_found,
            response.total_files_processed,
            response.total_files_failed,
            duration_ms,
        )
        return response
    except HTTPException as exc:
        duration_ms = int((perf_counter() - started_at) * 1000)
        logger.warning(
            "process_folder.fail input_folder=%s mode=%s http_status=%d duration_ms=%d detail=%s",
            requested_input_folder,
            requested_mode,
            exc.status_code,
            duration_ms,
            exc.detail,
        )
        raise
    except Exception as exc:
        duration_ms = int((perf_counter() - started_at) * 1000)
        logger.exception(
            "process_folder.fail_unhandled input_folder=%s mode=%s duration_ms=%d exception_type=%s",
            requested_input_folder,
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
