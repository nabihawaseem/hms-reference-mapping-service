from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

from customer_scope import CUSTOMER_ID
from db.cache_repository import fetch_all_cached_mappings
from pipeline.parser import _normalize_text
from utils.logger import get_logger

logger = get_logger(__name__)
_CACHE_SOURCE = "postgresql://public.primark_proxy"
_MAPPING_KEYS = ("pdf_description", "hms_description", "proxy_code")
_APOSTROPHE_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u0060": "'",
        "\u00b4": "'",
    }
)
_CACHE_LOCK = Lock()
_MAPPING_CACHE: "MappedDataCache | None" = None


class MappingCacheValidationError(ValueError):
    """Raised when cached mapping records are malformed."""


@dataclass(frozen=True)
class MappedDataCache:
    customer_id: Any
    customer_name: str
    generated_from: str
    mapping_count: int
    duplicates_exist: bool
    loaded_path: str
    lookup_by_description: dict[str, "CachedMappingEntry"]


@dataclass(frozen=True)
class CachedMappingEntry:
    pdf_description: str
    hms_description: str
    proxy_code: str


def normalize_cache_description(value: str) -> str:
    translated = str(value).translate(_APOSTROPHE_TRANSLATION)
    return _normalize_text(translated)


def _build_lookup(
    mappings: list[dict[str, Any]],
    issues: list[str],
) -> tuple[dict[str, CachedMappingEntry], bool]:
    lookup_by_description: dict[str, CachedMappingEntry] = {}
    first_seen_index_by_description: dict[str, int] = {}
    duplicates_exist = False

    for index, mapping in enumerate(mappings):
        if not isinstance(mapping, dict):
            issues.append(f"rows[{index}] must be an object")
            continue

        trimmed_values: dict[str, str] = {}
        for field_name in _MAPPING_KEYS:
            if field_name not in mapping:
                issues.append(f"rows[{index}] missing required key: '{field_name}'")
                continue

            field_value = mapping.get(field_name)
            if field_value is None:
                issues.append(f"rows[{index}].{field_name} is null")
                continue
            if not isinstance(field_value, str):
                issues.append(f"rows[{index}].{field_name} must be a string")
                continue

            trimmed_value = field_value.strip()
            if not trimmed_value:
                issues.append(f"rows[{index}].{field_name} is empty after trim")
                continue

            trimmed_values[field_name] = trimmed_value

        pdf_description = trimmed_values.get("pdf_description")
        hms_description = trimmed_values.get("hms_description")
        proxy_code = trimmed_values.get("proxy_code")
        if not pdf_description or not hms_description or not proxy_code:
            continue

        normalized_description = normalize_cache_description(pdf_description)
        if normalized_description in first_seen_index_by_description:
            duplicates_exist = True
            first_index = first_seen_index_by_description[normalized_description]
            issues.append(
                "duplicate pdf_description after normalization at "
                f"rows[{first_index}] and rows[{index}]: '{normalized_description}'"
            )
            continue

        first_seen_index_by_description[normalized_description] = index
        lookup_by_description[normalized_description] = CachedMappingEntry(
            pdf_description=pdf_description,
            hms_description=hms_description,
            proxy_code=proxy_code,
        )

    return lookup_by_description, duplicates_exist


def _empty_cache(*, generated_from: str, loaded_path: str) -> MappedDataCache:
    return MappedDataCache(
        customer_id=CUSTOMER_ID,
        customer_name="PRIMARK",
        generated_from=generated_from,
        mapping_count=0,
        duplicates_exist=False,
        loaded_path=loaded_path,
        lookup_by_description={},
    )


def _build_cache_from_rows(
    mappings: list[dict[str, Any]],
    *,
    loaded_path: str,
) -> MappedDataCache:
    issues: list[str] = []
    lookup_by_description, duplicates_exist = _build_lookup(mappings, issues)
    if issues:
        issue_lines = "\n".join(f"- {issue}" for issue in issues)
        raise MappingCacheValidationError(
            f"Mapped-data cache validation failed ({loaded_path}):\n{issue_lines}"
        )

    return MappedDataCache(
        customer_id=CUSTOMER_ID,
        customer_name="PRIMARK",
        generated_from="public.primark_proxy",
        mapping_count=len(mappings),
        duplicates_exist=duplicates_exist,
        loaded_path=loaded_path,
        lookup_by_description=lookup_by_description,
    )


def initialize_cache(cache_path: str | Path | None = None) -> MappedDataCache:
    """Initialize global mapping cache from PostgreSQL."""
    global _MAPPING_CACHE

    if cache_path is not None:
        logger.warning(
            "initialize_cache(cache_path=...) is ignored for PostgreSQL-backed cache."
        )

    loaded_path = _CACHE_SOURCE
    with _CACHE_LOCK:
        try:
            fetched_mappings = fetch_all_cached_mappings()
            _MAPPING_CACHE = _build_cache_from_rows(
                fetched_mappings,
                loaded_path=loaded_path,
            )
            logger.info(
                "Cache initialized from '%s' with %d mappings.",
                loaded_path,
                _MAPPING_CACHE.mapping_count,
            )
        except Exception as exc:
            logger.error(
                "Cache initialization failed from '%s'; continuing with empty cache. "
                "Details: %s",
                loaded_path,
                exc,
            )
            _MAPPING_CACHE = _empty_cache(
                generated_from="public.primark_proxy_error_fallback",
                loaded_path=loaded_path,
            )

        return _MAPPING_CACHE


def refresh_cache() -> MappedDataCache:
    """Refresh global mapping cache from PostgreSQL."""
    return initialize_cache()


def load_mapping_cache(cache_path: str | Path | None = None) -> MappedDataCache:
    global _MAPPING_CACHE

    if _MAPPING_CACHE is not None:
        return _MAPPING_CACHE

    return initialize_cache(cache_path=cache_path)


def clear_mapping_cache() -> None:
    global _MAPPING_CACHE
    with _CACHE_LOCK:
        _MAPPING_CACHE = None


def lookup_cached_mapping(
    mapping_cache: MappedDataCache,
    raw_description: str | None,
) -> CachedMappingEntry | None:
    if raw_description is None:
        return None

    normalized_description = normalize_cache_description(str(raw_description))
    if not normalized_description:
        return None

    return mapping_cache.lookup_by_description.get(normalized_description)


def lookup_cached_proxy_code(
    mapping_cache: MappedDataCache,
    raw_description: str | None,
) -> str | None:
    cached_mapping = lookup_cached_mapping(mapping_cache, raw_description)
    if cached_mapping is None:
        return None
    return cached_mapping.proxy_code
