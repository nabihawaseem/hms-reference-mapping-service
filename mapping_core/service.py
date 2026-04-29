from __future__ import annotations

from threading import Lock
from typing import Any

from models.match_models import MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.matcher import match_rows
from pipeline.parser import parse_description
from pipeline.proxy_loader import get_proxy_catalog_load_info, load_proxy_items
from utils.logger import get_logger

logger = get_logger(__name__)

_PROXY_CATALOG: list[ProxyItem] = []
_PROXY_LOOKUP_BY_ID: dict[int, ProxyItem] = {}
_PROXY_CATALOG_INITIALIZED = False
_PROXY_CATALOG_INIT_COUNT = 0
_PROXY_CATALOG_INIT_ATTEMPT_COUNT = 0
_PROXY_CATALOG_LOCK = Lock()


class MappingInputError(ValueError):
    """Raised when a mapping request is missing required input."""


def initialize_proxy_catalog(*, force_refresh: bool = False) -> None:
    """Load proxy catalog into process memory; retry when previous attempts failed."""
    global _PROXY_CATALOG, _PROXY_LOOKUP_BY_ID, _PROXY_CATALOG_INITIALIZED
    global _PROXY_CATALOG_INIT_COUNT, _PROXY_CATALOG_INIT_ATTEMPT_COUNT

    with _PROXY_CATALOG_LOCK:
        if _PROXY_CATALOG_INITIALIZED and not force_refresh:
            return

        _PROXY_CATALOG_INIT_ATTEMPT_COUNT += 1
        loaded_proxies: list[ProxyItem]
        load_succeeded = False
        try:
            loaded_proxies = list(load_proxy_items(force_refresh=force_refresh))
        except Exception as exc:
            loader_state = get_proxy_catalog_load_info()
            logger.warning(
                "Proxy catalog load failed; continuing with empty catalog. "
                "source='%s' status=%s details=%s",
                loader_state.get("source"),
                loader_state.get("status"),
                exc,
            )
            loaded_proxies = []
        else:
            loader_state = get_proxy_catalog_load_info()
            load_succeeded = bool(loader_state.get("load_succeeded"))

        _PROXY_CATALOG = loaded_proxies
        _PROXY_LOOKUP_BY_ID = {proxy_item.proxy_id: proxy_item for proxy_item in loaded_proxies}
        _PROXY_CATALOG_INITIALIZED = load_succeeded
        if load_succeeded:
            _PROXY_CATALOG_INIT_COUNT += 1
            logger.info(
                "Proxy catalog initialized from '%s' with %d items. "
                "attempt_count=%d init_count=%d",
                loader_state.get("source"),
                len(_PROXY_CATALOG),
                _PROXY_CATALOG_INIT_ATTEMPT_COUNT,
                _PROXY_CATALOG_INIT_COUNT,
            )
        else:
            logger.warning(
                "Proxy catalog initialization did not succeed. source='%s' status=%s "
                "catalog_size=%d attempt_count=%d last_error=%s",
                loader_state.get("source"),
                loader_state.get("status"),
                len(_PROXY_CATALOG),
                _PROXY_CATALOG_INIT_ATTEMPT_COUNT,
                loader_state.get("last_error"),
            )


def _ensure_proxy_catalog_initialized() -> None:
    if _PROXY_CATALOG_INITIALIZED:
        return
    initialize_proxy_catalog()


def _validate_description(description: str) -> str:
    cleaned = str(description or "").strip()
    if not cleaned:
        raise MappingInputError("description must not be empty")
    return cleaned


def _build_source_row(
    description: str,
    *,
    row_id: str,
) -> tuple[str, ParsedSourceRow, dict[str, Any]]:
    parsed_description = parse_description(description)
    normalized_description = str(parsed_description["normalized_description"])

    source_row = ParsedSourceRow(
        row_id=row_id,
        raw_description=description,
        canonical_description=str(parsed_description["canonical_description"]),
        normalized_description=normalized_description,
        pack_size=parsed_description["pack_size"],
        color=parsed_description["color"],
        segment=parsed_description["segment"],
        length_category=parsed_description["length_category"],
        features=list(parsed_description["features"]),
        tokens=list(parsed_description["tokens"]),
        identity_tokens=list(parsed_description["identity_tokens"]),
        variation_tokens=list(parsed_description["variation_tokens"]),
        noise_tokens=list(parsed_description["noise_tokens"]),
        family_signature=parsed_description["family_signature"],
        retrieval_keys=list(parsed_description["retrieval_keys"]),
    )
    return normalized_description, source_row, parsed_description


def _candidate_proxy_code(candidate_proxy_id: int) -> str:
    proxy_item = _PROXY_LOOKUP_BY_ID.get(candidate_proxy_id)
    if proxy_item is None:
        return str(candidate_proxy_id)
    return proxy_item.proxy_code


def _candidate_proxy_description(candidate_proxy_id: int) -> str | None:
    proxy_item = _PROXY_LOOKUP_BY_ID.get(candidate_proxy_id)
    if proxy_item is None:
        return None
    return proxy_item.description


def get_proxy_catalog_state() -> dict[str, Any]:
    loader_state = get_proxy_catalog_load_info()
    return {
        "initialized": _PROXY_CATALOG_INITIALIZED,
        "init_count": _PROXY_CATALOG_INIT_COUNT,
        "init_attempt_count": _PROXY_CATALOG_INIT_ATTEMPT_COUNT,
        "initialized_exactly_once": _PROXY_CATALOG_INITIALIZED and _PROXY_CATALOG_INIT_COUNT == 1,
        "catalog_size": len(_PROXY_CATALOG),
        "catalog_source": loader_state.get("source"),
        "load_status": loader_state.get("status"),
        "load_succeeded": loader_state.get("load_succeeded"),
        "last_loaded_at": loader_state.get("last_loaded_at"),
        "master_row_count": loader_state.get("master_row_count"),
        "detail_row_count": loader_state.get("detail_row_count"),
        "used_process_cache": loader_state.get("used_process_cache"),
        "last_error": loader_state.get("last_error"),
    }


def _build_top_candidates(match_result: MatchResult) -> list[dict[str, Any]]:
    return [
        {
            "proxy_id": candidate.proxy_id,
            "proxy_code": _candidate_proxy_code(candidate.proxy_id),
            "proxy_description": _candidate_proxy_description(candidate.proxy_id),
            "score": float(candidate.score),
        }
        for candidate in match_result.top_candidates[:3]
    ]


def _build_best_match(match_result: MatchResult) -> dict[str, Any]:
    selected_proxy_id = match_result.selected_proxy
    if selected_proxy_id is not None:
        selected_proxy = _PROXY_LOOKUP_BY_ID.get(selected_proxy_id)
        return {
            "proxy_code": (
                selected_proxy.proxy_code
                if selected_proxy is not None
                else str(selected_proxy_id)
            ),
            "proxy_description": (
                selected_proxy.description if selected_proxy is not None else None
            ),
            "confidence": float(match_result.confidence),
            "decision_stage": match_result.decision_stage,
        }

    if match_result.top_candidates:
        top_candidate = match_result.top_candidates[0]
        top_proxy = _PROXY_LOOKUP_BY_ID.get(top_candidate.proxy_id)
        return {
            "proxy_code": (
                top_proxy.proxy_code if top_proxy is not None else str(top_candidate.proxy_id)
            ),
            "proxy_description": top_proxy.description if top_proxy is not None else None,
            "confidence": float(top_candidate.score),
            "decision_stage": match_result.decision_stage,
        }

    return {
        "proxy_code": None,
        "proxy_description": None,
        "confidence": None,
        "decision_stage": None,
    }


def _build_diagnostics(
    *,
    parsed_description: dict[str, Any],
    match_result: MatchResult | None,
) -> dict[str, Any]:
    parser_diagnostics = {
        "pack_size": parsed_description["pack_size"],
        "color": parsed_description["color"],
        "segment": parsed_description["segment"],
        "length_category": parsed_description["length_category"],
        "features": list(parsed_description["features"]),
        "tokens": list(parsed_description["tokens"]),
        "identity_tokens": list(parsed_description["identity_tokens"]),
        "variation_tokens": list(parsed_description["variation_tokens"]),
        "noise_tokens": list(parsed_description["noise_tokens"]),
        "family_signature": parsed_description["family_signature"],
        "retrieval_keys": list(parsed_description["retrieval_keys"]),
    }
    proxy_cache_diagnostics = {
        **get_proxy_catalog_state(),
    }

    if match_result is None:
        return {
            "parser": parser_diagnostics,
            "matching": {
                "status": None,
                "decision_stage": None,
                "reason": None,
                "confidence": None,
                "score_gap": None,
                "top_candidates_source": "match_result.top_candidates_scored",
                "top_candidate_ranks": [],
                "debug_fields": {},
            },
            "proxy_cache": proxy_cache_diagnostics,
        }

    return {
        "parser": parser_diagnostics,
        "matching": {
            "status": match_result.status,
            "decision_stage": match_result.decision_stage,
            "reason": match_result.reason,
            "confidence": float(match_result.confidence),
            "score_gap": match_result.score_gap,
            "top_candidates_source": "match_result.top_candidates_scored",
            "top_candidate_ranks": [candidate.rank for candidate in match_result.top_candidates[:3]],
            "debug_fields": dict(match_result.debug_fields),
        },
        "proxy_cache": proxy_cache_diagnostics,
    }


def map_single_description(description: str) -> dict[str, Any]:
    cleaned_description = _validate_description(description)
    _ensure_proxy_catalog_initialized()

    normalized_description, source_row, parsed_description = _build_source_row(
        cleaned_description,
        row_id="row_1",
    )

    match_results = match_rows([source_row], _PROXY_CATALOG)
    if not match_results:
        logger.warning(
            "Matcher produced no results for normalized_description='%s'. proxy_cache=%s",
            normalized_description,
            get_proxy_catalog_state(),
        )
        return {
            "input_description": cleaned_description,
            "normalized_description": normalized_description,
            "status": "no_match",
            "best_match": {
                "proxy_code": None,
                "proxy_description": None,
                "confidence": None,
                "decision_stage": None,
            },
            "top_candidates": [],
            "diagnostics": _build_diagnostics(
                parsed_description=parsed_description,
                match_result=None,
            ),
        }

    match_result = match_results[0]
    top_candidates = _build_top_candidates(match_result)
    best_match = _build_best_match(match_result)
    review_reason = match_result.debug_fields.get("review_reason")
    if match_result.status == "review" and review_reason == "no_candidates":
        logger.warning(
            "Row '%s' ended with review/no_candidates. normalized_description='%s' "
            "retrieval_path=%s retrieval_level=%s proxy_cache=%s",
            source_row.row_id,
            normalized_description,
            match_result.debug_fields.get("candidate_retrieval_path"),
            match_result.debug_fields.get("candidate_retrieval_level"),
            get_proxy_catalog_state(),
        )

    return {
        "input_description": cleaned_description,
        "normalized_description": normalized_description,
        "status": match_result.status,
        "best_match": best_match,
        "top_candidates": top_candidates,
        "diagnostics": _build_diagnostics(
            parsed_description=parsed_description,
            match_result=match_result,
        ),
    }


def map_batch(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    _ensure_proxy_catalog_initialized()

    mapped_rows: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise MappingInputError("each row must be an object")

        row_id = str(row.get("id") or "").strip()
        if not row_id:
            raise MappingInputError("each row must include a non-empty id")

        description = _validate_description(str(row.get("description") or ""))
        mapped_rows.append(
            {
                "id": row_id,
                **map_single_description(description),
            }
        )

    return mapped_rows
