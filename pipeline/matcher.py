from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from models.match_models import MatchCandidate, MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from utils.decorators import log_step, time_execution

_SCORING_RULES_PATH = Path(__file__).resolve().parents[1] / "config" / "scoring_rules.json"
_THRESHOLDS_PATH = Path(__file__).resolve().parents[1] / "config" / "thresholds.json"
_CLUSTER_ATTRIBUTES = ("pack_size", "segment", "length_category")


@lru_cache(maxsize=1)
def _load_scoring_rules() -> dict[str, float]:
    with _SCORING_RULES_PATH.open("r", encoding="utf-8") as file_handle:
        rules = json.load(file_handle)
    return {str(key): float(value) for key, value in rules.items()}


@lru_cache(maxsize=1)
def _load_thresholds() -> dict[str, float]:
    with _THRESHOLDS_PATH.open("r", encoding="utf-8") as file_handle:
        rules = json.load(file_handle)
    return {str(key): float(value) for key, value in rules.items()}


def _tokenize(description: str) -> set[str]:
    return {token for token in description.split() if token}


def exact_match(
    source_row: ParsedSourceRow,
    proxy_records: list[ProxyItem],
) -> list[ProxyItem]:
    """Return proxies whose canonical description exactly matches the source row."""
    return sorted(
        [
            proxy
            for proxy in proxy_records
            if source_row.canonical_description
            and proxy.canonical_description == source_row.canonical_description
        ],
        key=lambda proxy: proxy.proxy_id,
    )


def cluster_filter(
    source_row: ParsedSourceRow,
    proxy_records: list[ProxyItem],
) -> list[ProxyItem]:
    """Reduce candidate proxies using pack size, segment, and length category."""
    clustered_records = list(proxy_records)

    for attribute in _CLUSTER_ATTRIBUTES:
        source_value = getattr(source_row, attribute)
        if not source_value:
            continue

        narrowed_records = [
            proxy for proxy in clustered_records if getattr(proxy, attribute) == source_value
        ]
        if narrowed_records:
            clustered_records = narrowed_records

    return clustered_records


def compute_score(source_row: ParsedSourceRow, proxy_item: ProxyItem) -> MatchCandidate:
    """Compute a weighted candidate score and match diagnostics."""
    scoring_rules = _load_scoring_rules()
    matched_attributes: list[str] = []
    missing_attributes: list[str] = []
    conflicting_attributes: list[str] = []
    raw_score = 0.0
    max_score = 0.0

    attribute_weights = {
        "pack_size": scoring_rules.get("pack_size", 30.0),
        "length_category": scoring_rules.get("length_category", 25.0),
        "segment": scoring_rules.get("segment", 20.0),
        "color": scoring_rules.get("color", 5.0),
    }

    for attribute, weight in attribute_weights.items():
        source_value = getattr(source_row, attribute)
        proxy_value = getattr(proxy_item, attribute)
        if not source_value:
            continue

        max_score += weight
        if not proxy_value:
            missing_attributes.append(attribute)
            continue
        if source_value == proxy_value:
            raw_score += weight
            matched_attributes.append(attribute)
            continue

        conflicting_attributes.append(attribute)

    feature_weight = scoring_rules.get("feature", 10.0)
    source_features = sorted({feature for feature in source_row.features if feature})
    proxy_features = {feature for feature in proxy_item.features if feature}
    max_score += feature_weight * len(source_features)

    for feature in source_features:
        attribute_name = f"feature:{feature}"
        if feature in proxy_features:
            raw_score += feature_weight
            matched_attributes.append(attribute_name)
        else:
            missing_attributes.append(attribute_name)

    token_weight = scoring_rules.get("token_overlap", 2.0)
    source_tokens = _tokenize(source_row.canonical_description)
    proxy_tokens = _tokenize(proxy_item.canonical_description)
    overlapping_tokens = source_tokens & proxy_tokens
    max_score += token_weight * len(source_tokens)
    raw_score += token_weight * len(overlapping_tokens)

    score = raw_score / max_score if max_score else 0.0
    return MatchCandidate(
        row_id=source_row.row_id,
        proxy_id=proxy_item.proxy_id,
        score=round(score, 4),
        rank=0,
        matched_attributes=matched_attributes,
        missing_attributes=missing_attributes,
        conflicting_attributes=conflicting_attributes,
    )


def rank_candidates(
    candidates: list[MatchCandidate],
    limit: int = 3,
) -> list[MatchCandidate]:
    """Sort candidates deterministically and assign ranks."""
    ordered_candidates = sorted(
        candidates,
        key=lambda candidate: (
            -candidate.score,
            len(candidate.conflicting_attributes),
            -len(candidate.matched_attributes),
            candidate.proxy_id,
        ),
    )

    return [
        candidate.model_copy(update={"rank": index})
        for index, candidate in enumerate(ordered_candidates[:limit], start=1)
    ]


def _build_exact_match_candidates(
    source_row: ParsedSourceRow,
    proxies: list[ProxyItem],
) -> list[MatchCandidate]:
    candidates: list[MatchCandidate] = []
    for proxy in proxies:
        matched_attributes = ["canonical_description"]
        for attribute in ("pack_size", "color", "segment", "length_category"):
            source_value = getattr(source_row, attribute)
            proxy_value = getattr(proxy, attribute)
            if source_value and proxy_value == source_value:
                matched_attributes.append(attribute)

        for feature in sorted(set(source_row.features) & set(proxy.features)):
            matched_attributes.append(f"feature:{feature}")

        candidates.append(
            MatchCandidate(
                row_id=source_row.row_id,
                proxy_id=proxy.proxy_id,
                score=1.0,
                rank=0,
                matched_attributes=matched_attributes,
                missing_attributes=[],
                conflicting_attributes=[],
            )
        )

    return rank_candidates(candidates)


def _build_match_result(
    source_row: ParsedSourceRow,
    candidates: list[MatchCandidate],
) -> MatchResult:
    if not candidates:
        return MatchResult(
            row_id=source_row.row_id,
            status="no_match",
            selected_proxy=None,
            confidence=0.0,
            reason="No proxy candidates available for this row.",
            top_candidates=[],
        )

    top_candidate = candidates[0]
    thresholds = _load_thresholds()
    auto_accept = thresholds.get("auto_accept", 0.9)
    review = thresholds.get("review", 0.6)
    reject = thresholds.get("reject", 0.3)

    if top_candidate.score >= auto_accept:
        return MatchResult(
            row_id=source_row.row_id,
            status="matched",
            selected_proxy=top_candidate.proxy_id,
            confidence=top_candidate.score,
            reason="Top candidate passed the deterministic auto-accept threshold.",
            top_candidates=candidates,
        )

    if top_candidate.score < reject:
        return MatchResult(
            row_id=source_row.row_id,
            status="no_match",
            selected_proxy=None,
            confidence=top_candidate.score,
            reason="Top candidate score fell below the deterministic rejection threshold.",
            top_candidates=candidates,
        )

    if top_candidate.score >= review:
        return MatchResult(
            row_id=source_row.row_id,
            status="review",
            selected_proxy=top_candidate.proxy_id,
            confidence=top_candidate.score,
            reason="Top candidate requires review after deterministic scoring.",
            top_candidates=candidates,
        )

    return MatchResult(
        row_id=source_row.row_id,
        status="review",
        selected_proxy=top_candidate.proxy_id,
        confidence=top_candidate.score,
        reason="Top candidate is below auto-accept and should be reviewed.",
        top_candidates=candidates,
    )


@time_execution
@log_step
def match_rows(
    source_records: list[ParsedSourceRow],
    proxy_records: list[ProxyItem],
) -> list[MatchResult]:
    """Match parsed source rows against proxies using deterministic rules."""
    results: list[MatchResult] = []
    if not source_records:
        return results

    for source_row in source_records:
        exact_proxies = exact_match(source_row, proxy_records)
        if exact_proxies:
            exact_candidates = _build_exact_match_candidates(source_row, exact_proxies)
            results.append(
                MatchResult(
                    row_id=source_row.row_id,
                    status="matched",
                    selected_proxy=exact_candidates[0].proxy_id,
                    confidence=1.0,
                    reason="Exact canonical description match.",
                    top_candidates=exact_candidates,
                )
            )
            continue

        clustered_proxies = cluster_filter(source_row, proxy_records)
        scored_candidates = [compute_score(source_row, proxy) for proxy in clustered_proxies]
        ranked_candidates = rank_candidates(scored_candidates)
        results.append(_build_match_result(source_row, ranked_candidates))

    return results


def match_records(
    source_records: list[ParsedSourceRow],
    proxy_records: list[ProxyItem],
) -> list[MatchCandidate]:
    """Compatibility alias returning flattened top candidates from match_rows."""
    flattened_candidates: list[MatchCandidate] = []
    for result in match_rows(source_records, proxy_records):
        flattened_candidates.extend(result.top_candidates)
    return flattened_candidates
