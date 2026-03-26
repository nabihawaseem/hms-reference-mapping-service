from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
import re
from typing import Any

from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow

_STRUCTURED_FIELDS = ("pack_size", "segment", "length_category")


@dataclass(slots=True)
class ProxyCandidateIndex:
    """In-memory indexes used for deterministic proxy candidate retrieval."""

    proxy_by_id: dict[int, ProxyItem]
    all_proxy_ids: list[int]
    family_signature_index: dict[str, list[int]]
    pack_size_index: dict[str, list[int]]
    segment_index: dict[str, list[int]]
    length_category_index: dict[str, list[int]]
    identity_token_index: dict[str, list[int]]
    retrieval_key_index: dict[str, list[int]]


@dataclass(slots=True)
class CandidateRetrievalResult:
    """Candidate subset plus the retrieval path used to obtain it."""

    candidates: list[ProxyItem]
    retrieval_level: int
    retrieval_path: str
    diagnostics: dict[str, Any] = field(default_factory=dict)


_CACHED_INDEX: ProxyCandidateIndex | None = None
_CACHED_INDEX_FINGERPRINT: tuple[tuple[Any, ...], ...] | None = None


def _normalize_key(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip().upper()
    return normalized or None


def _source_has_boys_girls_abbreviation(raw_description: str | None) -> bool:
    if raw_description is None:
        return False
    return bool(re.search(r"\b(?:BS|GS)\b", str(raw_description).upper()))


def _add_posting(index: dict[str, list[int]], key: str | None, proxy_id: int) -> None:
    normalized_key = _normalize_key(key)
    if normalized_key is None:
        return

    postings = index.setdefault(normalized_key, [])
    if proxy_id not in postings:
        postings.append(proxy_id)


def _dedupe_preserving_order(values: list[int]) -> list[int]:
    seen: set[int] = set()
    deduped: list[int] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped


def _ordered_ids_from_set(all_ids: list[int], values: set[int]) -> list[int]:
    if not values:
        return []
    return [proxy_id for proxy_id in all_ids if proxy_id in values]


def _candidates_from_ids(candidate_ids: list[int], index: ProxyCandidateIndex) -> list[ProxyItem]:
    return [index.proxy_by_id[proxy_id] for proxy_id in candidate_ids if proxy_id in index.proxy_by_id]


def _collect_ids_by_terms(index_map: dict[str, list[int]], terms: list[str]) -> tuple[list[int], list[str]]:
    collected_ids: list[int] = []
    matched_terms: list[str] = []
    seen_ids: set[int] = set()

    for term in terms:
        normalized_term = _normalize_key(term)
        if normalized_term is None:
            continue
        postings = index_map.get(normalized_term, [])
        if not postings:
            continue

        matched_terms.append(normalized_term)
        for proxy_id in postings:
            if proxy_id in seen_ids:
                continue
            seen_ids.add(proxy_id)
            collected_ids.append(proxy_id)

    return collected_ids, matched_terms


def _proxy_items_fingerprint(proxy_items: list[ProxyItem]) -> tuple[tuple[Any, ...], ...]:
    return tuple(
        (
            proxy_item.proxy_id,
            _normalize_key(proxy_item.family_signature),
            _normalize_key(proxy_item.pack_size),
            _normalize_key(proxy_item.segment),
            _normalize_key(proxy_item.length_category),
            tuple(_normalize_key(token) for token in proxy_item.identity_tokens),
            tuple(_normalize_key(key) for key in proxy_item.retrieval_keys),
        )
        for proxy_item in proxy_items
    )


def clear_proxy_candidate_index_cache() -> None:
    """Clear process-local candidate-index cache."""
    global _CACHED_INDEX, _CACHED_INDEX_FINGERPRINT
    _CACHED_INDEX = None
    _CACHED_INDEX_FINGERPRINT = None


def build_proxy_candidate_index(
    proxy_items: list[ProxyItem],
    *,
    use_cache: bool = True,
    force_refresh: bool = False,
) -> ProxyCandidateIndex:
    """Build retrieval indexes keyed by family and identity attributes."""
    global _CACHED_INDEX, _CACHED_INDEX_FINGERPRINT

    fingerprint = _proxy_items_fingerprint(proxy_items)
    if use_cache and not force_refresh and _CACHED_INDEX is not None:
        if _CACHED_INDEX_FINGERPRINT == fingerprint:
            return _CACHED_INDEX

    proxy_by_id: dict[int, ProxyItem] = {}
    all_proxy_ids: list[int] = []
    family_signature_index: dict[str, list[int]] = {}
    pack_size_index: dict[str, list[int]] = {}
    segment_index: dict[str, list[int]] = {}
    length_category_index: dict[str, list[int]] = {}
    identity_token_index: dict[str, list[int]] = {}
    retrieval_key_index: dict[str, list[int]] = {}

    for proxy_item in proxy_items:
        proxy_id = proxy_item.proxy_id
        if proxy_id not in proxy_by_id:
            all_proxy_ids.append(proxy_id)
        proxy_by_id[proxy_id] = proxy_item

        _add_posting(family_signature_index, proxy_item.family_signature, proxy_id)
        _add_posting(pack_size_index, proxy_item.pack_size, proxy_id)
        _add_posting(segment_index, proxy_item.segment, proxy_id)
        _add_posting(length_category_index, proxy_item.length_category, proxy_id)

        for identity_token in proxy_item.identity_tokens:
            _add_posting(identity_token_index, identity_token, proxy_id)
        for retrieval_key in proxy_item.retrieval_keys:
            _add_posting(retrieval_key_index, retrieval_key, proxy_id)

    built_index = ProxyCandidateIndex(
        proxy_by_id=proxy_by_id,
        all_proxy_ids=all_proxy_ids,
        family_signature_index=family_signature_index,
        pack_size_index=pack_size_index,
        segment_index=segment_index,
        length_category_index=length_category_index,
        identity_token_index=identity_token_index,
        retrieval_key_index=retrieval_key_index,
    )

    if use_cache:
        _CACHED_INDEX = built_index
        _CACHED_INDEX_FINGERPRINT = fingerprint

    return built_index


def retrieve_candidates_for_source(
    source_row: ParsedSourceRow,
    candidate_index: ProxyCandidateIndex,
) -> CandidateRetrievalResult:
    """Retrieve a reduced proxy subset using family->structured->token fallback."""

    diagnostics: dict[str, Any] = {
        "row_id": source_row.row_id,
    }
    source_has_segment_abbreviation = _source_has_boys_girls_abbreviation(
        source_row.raw_description
    )
    diagnostics["source_has_segment_abbreviation"] = source_has_segment_abbreviation

    source_family_signature = _normalize_key(source_row.family_signature)
    family_ids = (
        list(candidate_index.family_signature_index.get(source_family_signature, []))
        if source_family_signature
        else []
    )
    diagnostics["family_signature"] = source_family_signature
    diagnostics["level1_hits"] = len(family_ids)
    if family_ids:
        return CandidateRetrievalResult(
            candidates=_candidates_from_ids(family_ids, candidate_index),
            retrieval_level=1,
            retrieval_path="level1:family_signature_exact",
            diagnostics={
                **diagnostics,
                "selected_candidate_count": len(family_ids),
            },
        )

    structured_requests: dict[str, str] = {}
    structured_hits: dict[str, int] = {}
    structured_postings: dict[str, list[int]] = {}
    structured_field_values = (
        ("pack_size", source_row.pack_size, candidate_index.pack_size_index),
        ("segment", source_row.segment, candidate_index.segment_index),
        ("length_category", source_row.length_category, candidate_index.length_category_index),
    )
    for field_name, raw_value, index_map in structured_field_values:
        if field_name == "segment" and source_has_segment_abbreviation:
            continue
        normalized_value = _normalize_key(raw_value)
        if normalized_value is None:
            continue
        postings = list(index_map.get(normalized_value, []))
        structured_requests[field_name] = normalized_value
        structured_hits[field_name] = len(postings)
        if postings:
            structured_postings[field_name] = postings

    diagnostics["structured_filters"] = structured_requests
    diagnostics["structured_hit_counts"] = structured_hits

    if len(structured_postings) >= 2:
        posting_sets = {field: set(ids) for field, ids in structured_postings.items()}
        ordered_fields = [field for field in _STRUCTURED_FIELDS if field in structured_postings]

        combo_plan: list[tuple[str, ...]] = []
        full_combo = tuple(ordered_fields)
        combo_plan.append(full_combo)

        if len(ordered_fields) > 2:
            for combo_size in range(len(ordered_fields) - 1, 1, -1):
                combo_plan.extend(combinations(ordered_fields, combo_size))

        seen_combos: set[tuple[str, ...]] = set()
        for combo in combo_plan:
            if combo in seen_combos:
                continue
            seen_combos.add(combo)

            combo_ids = set.intersection(*(posting_sets[field] for field in combo))
            if not combo_ids:
                continue

            ordered_ids = _ordered_ids_from_set(candidate_index.all_proxy_ids, combo_ids)
            return CandidateRetrievalResult(
                candidates=_candidates_from_ids(ordered_ids, candidate_index),
                retrieval_level=2,
                retrieval_path=f"level2:structured_intersection:{'+'.join(combo)}",
                diagnostics={
                    **diagnostics,
                    "selected_candidate_count": len(ordered_ids),
                },
            )

    for field_name in _STRUCTURED_FIELDS:
        postings = structured_postings.get(field_name, [])
        if not postings:
            continue
        return CandidateRetrievalResult(
            candidates=_candidates_from_ids(postings, candidate_index),
            retrieval_level=2,
            retrieval_path=f"level2:structured_single:{field_name}",
            diagnostics={
                **diagnostics,
                "selected_candidate_count": len(postings),
            },
        )

    retrieval_key_ids, retrieval_key_matches = _collect_ids_by_terms(
        candidate_index.retrieval_key_index,
        source_row.retrieval_keys,
    )
    identity_token_ids, identity_token_matches = _collect_ids_by_terms(
        candidate_index.identity_token_index,
        source_row.identity_tokens,
    )
    token_based_ids = _dedupe_preserving_order(retrieval_key_ids + identity_token_ids)

    diagnostics["level3_retrieval_key_matches"] = retrieval_key_matches
    diagnostics["level3_identity_token_matches"] = identity_token_matches
    diagnostics["level3_retrieval_key_hits"] = len(retrieval_key_ids)
    diagnostics["level3_identity_token_hits"] = len(identity_token_ids)

    if token_based_ids:
        path_suffix = []
        if retrieval_key_ids:
            path_suffix.append("retrieval_keys")
        if identity_token_ids:
            path_suffix.append("identity_tokens")
        return CandidateRetrievalResult(
            candidates=_candidates_from_ids(token_based_ids, candidate_index),
            retrieval_level=3,
            retrieval_path=f"level3:{'+'.join(path_suffix)}",
            diagnostics={
                **diagnostics,
                "selected_candidate_count": len(token_based_ids),
            },
        )

    return CandidateRetrievalResult(
        candidates=[],
        retrieval_level=3,
        retrieval_path="no_candidates",
        diagnostics={
            **diagnostics,
            "selected_candidate_count": 0,
            "no_candidates_reason": (
                "No candidates found from family signature, structured filters, "
                "or retrieval-key/identity-token lookups."
            ),
        },
    )
