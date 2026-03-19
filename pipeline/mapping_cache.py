from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

_CACHE_PATH = Path(__file__).resolve().parents[1] / "data" / "mapped_data.json"
_TOP_LEVEL_KEYS = {"customer_id", "customer_name", "generated_from", "mappings"}
_MAPPING_KEYS = {"pdf_description", "hms_description", "proxy_code"}
_APOSTROPHE_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u0060": "'",
        "\u00b4": "'",
    }
)


class MappingCacheValidationError(ValueError):
    """Raised when mapped_data.json is missing, unreadable, or malformed."""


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
    normalized = value.translate(_APOSTROPHE_TRANSLATION)
    normalized = normalized.strip().upper()
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def _read_cache_json(cache_path: Path) -> Any:
    try:
        with cache_path.open("r", encoding="utf-8") as file_handle:
            return json.load(file_handle)
    except FileNotFoundError as exc:
        raise MappingCacheValidationError(
            f"Mapped-data cache file is missing: {cache_path}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise MappingCacheValidationError(
            "Mapped-data cache contains invalid JSON "
            f"({cache_path}:{exc.lineno}:{exc.colno}): {exc.msg}"
        ) from exc
    except OSError as exc:
        raise MappingCacheValidationError(
            f"Mapped-data cache file is unreadable: {cache_path}. Details: {exc}"
        ) from exc


def _validate_top_level_fields(payload: dict[str, Any], issues: list[str]) -> None:
    customer_id = payload.get("customer_id")
    if customer_id is None:
        issues.append("top-level key 'customer_id' is null")
    elif isinstance(customer_id, str) and not customer_id.strip():
        issues.append("top-level key 'customer_id' is empty after trim")

    customer_name = payload.get("customer_name")
    if customer_name is None:
        issues.append("top-level key 'customer_name' is null")
    elif not isinstance(customer_name, str):
        issues.append("top-level key 'customer_name' must be a string")
    elif not customer_name.strip():
        issues.append("top-level key 'customer_name' is empty after trim")

    generated_from = payload.get("generated_from")
    if generated_from is None:
        issues.append("top-level key 'generated_from' is null")
    elif not isinstance(generated_from, str):
        issues.append("top-level key 'generated_from' must be a string")
    elif not generated_from.strip():
        issues.append("top-level key 'generated_from' is empty after trim")


def _validate_and_build_lookup(
    mappings: list[Any],
    issues: list[str],
) -> tuple[dict[str, CachedMappingEntry], bool]:
    lookup_by_description: dict[str, CachedMappingEntry] = {}
    first_seen_index_by_description: dict[str, int] = {}
    duplicates_exist = False

    for index, mapping in enumerate(mappings):
        if not isinstance(mapping, dict):
            issues.append(f"mappings[{index}] must be an object")
            continue

        mapping_keys = set(mapping.keys())
        missing_mapping_keys = sorted(_MAPPING_KEYS - mapping_keys)
        unexpected_mapping_keys = sorted(mapping_keys - _MAPPING_KEYS)
        if missing_mapping_keys:
            issues.append(
                f"mappings[{index}] missing required keys: {missing_mapping_keys}"
            )
        if unexpected_mapping_keys:
            issues.append(
                f"mappings[{index}] has unexpected keys "
                f"(entry must be exact): {unexpected_mapping_keys}"
            )

        trimmed_values: dict[str, str] = {}
        for field_name in ("pdf_description", "hms_description", "proxy_code"):
            if field_name not in mapping:
                continue

            field_value = mapping[field_name]
            if field_value is None:
                issues.append(f"mappings[{index}].{field_name} is null")
                continue
            if not isinstance(field_value, str):
                issues.append(f"mappings[{index}].{field_name} must be a string")
                continue

            trimmed_value = field_value.strip()
            if not trimmed_value:
                issues.append(f"mappings[{index}].{field_name} is empty after trim")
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
                f"mappings[{first_index}] and mappings[{index}]: '{normalized_description}'"
            )
            continue

        first_seen_index_by_description[normalized_description] = index
        lookup_by_description[normalized_description] = CachedMappingEntry(
            pdf_description=pdf_description,
            hms_description=hms_description,
            proxy_code=proxy_code,
        )

    return lookup_by_description, duplicates_exist


def _validate_cache_payload(payload: Any, cache_path: Path) -> MappedDataCache:
    issues: list[str] = []
    if not isinstance(payload, dict):
        issues.append("top-level JSON value must be an object")
    else:
        top_level_keys = set(payload.keys())
        missing_top_level_keys = sorted(_TOP_LEVEL_KEYS - top_level_keys)
        unexpected_top_level_keys = sorted(top_level_keys - _TOP_LEVEL_KEYS)
        if missing_top_level_keys:
            issues.append(f"missing top-level keys: {missing_top_level_keys}")
        if unexpected_top_level_keys:
            issues.append(
                "unexpected top-level keys (structure must be exact): "
                f"{unexpected_top_level_keys}"
            )

        _validate_top_level_fields(payload, issues)

    if not isinstance(payload, dict):
        mappings: list[Any] = []
    else:
        mappings = payload.get("mappings", [])
        if payload.get("mappings") is None:
            issues.append("top-level key 'mappings' is null")
            mappings = []
        elif not isinstance(payload.get("mappings"), list):
            issues.append("top-level key 'mappings' must be a list")
            mappings = []

    lookup_by_description, duplicates_exist = _validate_and_build_lookup(mappings, issues)
    if issues:
        issue_lines = "\n".join(f"- {issue}" for issue in issues)
        raise MappingCacheValidationError(
            f"Mapped-data cache validation failed ({cache_path}):\n{issue_lines}"
        )

    return MappedDataCache(
        customer_id=payload["customer_id"],
        customer_name=payload["customer_name"].strip(),
        generated_from=payload["generated_from"].strip(),
        mapping_count=len(mappings),
        duplicates_exist=duplicates_exist,
        loaded_path=str(cache_path.resolve()),
        lookup_by_description=lookup_by_description,
    )


@lru_cache(maxsize=1)
def load_mapping_cache(cache_path: str | Path | None = None) -> MappedDataCache:
    resolved_path = (Path(cache_path) if cache_path is not None else _CACHE_PATH).resolve()
    payload = _read_cache_json(resolved_path)
    validated_cache = _validate_cache_payload(payload, resolved_path)
    return MappedDataCache(
        customer_id=validated_cache.customer_id,
        customer_name=validated_cache.customer_name,
        generated_from=validated_cache.generated_from,
        mapping_count=validated_cache.mapping_count,
        duplicates_exist=validated_cache.duplicates_exist,
        loaded_path=str(resolved_path),
        lookup_by_description=validated_cache.lookup_by_description,
    )


def clear_mapping_cache() -> None:
    load_mapping_cache.cache_clear()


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
