from __future__ import annotations

import json
<<<<<<< HEAD
=======
import re
>>>>>>> 0bed516 (Performed: EDA on data)
from functools import lru_cache
from pathlib import Path

from models.match_models import MatchCandidate, MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
<<<<<<< HEAD
=======
from pipeline.candidate_retriever import build_proxy_candidate_index, retrieve_candidates_for_source
>>>>>>> 0bed516 (Performed: EDA on data)
from utils.decorators import log_step, time_execution

_SCORING_RULES_PATH = Path(__file__).resolve().parents[1] / "config" / "scoring_rules.json"
_THRESHOLDS_PATH = Path(__file__).resolve().parents[1] / "config" / "thresholds.json"
_CLUSTER_ATTRIBUTES = ("pack_size", "segment", "length_category")
<<<<<<< HEAD
=======
_DEFAULT_DIRECT_ACCEPT_THRESHOLD = 0.85
_DEFAULT_FAMILY_ACCEPT_THRESHOLD = 0.9
_STRONG_FAMILY_CONFLICT_PREFIX = "family_conflict:"
_STRONG_IDENTITY_TOKENS = {
    "ARCH",
    "CUSHION",
    "THERMAL",
    "CORE",
    "CREW",
    "TRAINER",
    "ANKLE",
    "LINER",
    "QUARTER",
}
_STRONG_IDENTITY_PHRASES = (("TRAINER", "LINER"),)
_AUDIENCE_IDENTITY_TOKENS = {
    "BABY",
    "BOYS",
    "GIRLS",
    "KIDS",
    "LADIES",
    "MEN",
    "MENS",
    "WOMEN",
    "WOMENS",
}
_MERCHANDISING_IDENTITY_TOKENS = {
    "BASIC",
    "CLASSIC",
    "CORE",
    "ESSENTIAL",
    "EVERYDAY",
    "PREMIUM",
    "STANDARD",
    "VALUE",
}
_FAMILY_REFINEMENT_IDENTITY_TOKENS = {
    "ANKLE",
    "ARCH",
    "CREW",
    "CUSHION",
    "CUT",
    "HIGH",
    "KNEE",
    "LINER",
    "LOW",
    "NO",
    "QUARTER",
    "SHOW",
    "THERMAL",
    "TRAINER",
}
_IDENTITY_EQUIVALENCE_GROUPS = (
    {"MEN", "MENS"},
    {"WOMEN", "WOMENS", "LADIES"},
    {"BOY", "BOYS"},
    {"GIRL", "GIRLS"},
)
>>>>>>> 0bed516 (Performed: EDA on data)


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


<<<<<<< HEAD
=======
def _normalize_identity_token(token: str) -> str:
    normalized = re.sub(r"[^A-Z0-9]", "", token.upper())
    return normalized


def _identity_token_set(tokens: list[str]) -> set[str]:
    return {
        normalized
        for normalized in (_normalize_identity_token(token) for token in tokens)
        if normalized
    }


def _append_unique(items: list[str], value: str) -> None:
    if value not in items:
        items.append(value)


def _expand_identity_equivalents(tokens: set[str]) -> set[str]:
    expanded_tokens = set(tokens)
    for group in _IDENTITY_EQUIVALENCE_GROUPS:
        if expanded_tokens & group:
            expanded_tokens.update(group)
    return expanded_tokens


def _proxy_only_identity_penalty(
    source_identity_tokens: set[str],
    proxy_identity_tokens: set[str],
    scoring_rules: dict[str, float],
) -> tuple[float, list[str]]:
    supported_source_tokens = _expand_identity_equivalents(source_identity_tokens)
    proxy_only_tokens = sorted(
        token for token in proxy_identity_tokens if token not in supported_source_tokens
    )
    if not proxy_only_tokens:
        return 0.0, []

    audience_penalty = scoring_rules.get("proxy_only_audience_penalty", 8.0)
    merchandising_penalty = scoring_rules.get("proxy_only_merchandising_penalty", 6.0)
    refinement_penalty = scoring_rules.get("proxy_only_refinement_penalty", 4.0)
    penalty_cap = scoring_rules.get("proxy_only_penalty_cap", 18.0)

    total_penalty = 0.0
    conflicts: list[str] = []
    for token in proxy_only_tokens:
        if token in _AUDIENCE_IDENTITY_TOKENS:
            total_penalty += audience_penalty
            _append_unique(conflicts, f"family_conflict:proxy_only_audience:{token.lower()}")
            continue

        if token in _MERCHANDISING_IDENTITY_TOKENS:
            total_penalty += merchandising_penalty
            _append_unique(conflicts, f"family_conflict:proxy_only_merchandising:{token.lower()}")
            continue

        if token in _FAMILY_REFINEMENT_IDENTITY_TOKENS:
            total_penalty += refinement_penalty
            _append_unique(conflicts, f"family_conflict:proxy_only_refinement:{token.lower()}")

    if penalty_cap >= 0:
        total_penalty = min(total_penalty, penalty_cap)
    return total_penalty, conflicts


>>>>>>> 0bed516 (Performed: EDA on data)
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

<<<<<<< HEAD
    attribute_weights = {
        "pack_size": scoring_rules.get("pack_size", 30.0),
        "length_category": scoring_rules.get("length_category", 25.0),
=======
    length_category_weight = scoring_rules.get("length_category", 25.0)
    wearable_length_bonus = scoring_rules.get("wearable_length_bonus", 12.0)
    attribute_weights = {
        "pack_size": scoring_rules.get("pack_size", 30.0),
        "length_category": length_category_weight + wearable_length_bonus,
>>>>>>> 0bed516 (Performed: EDA on data)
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

<<<<<<< HEAD
    token_weight = scoring_rules.get("token_overlap", 2.0)
=======
    source_identity_tokens = _identity_token_set(source_row.identity_tokens)
    proxy_identity_tokens = _identity_token_set(proxy_item.identity_tokens)
    source_strong_identity_tokens = sorted(source_identity_tokens & _STRONG_IDENTITY_TOKENS)
    strong_identity_weight = scoring_rules.get("strong_identity", 16.0)
    strong_identity_phrase_weight = scoring_rules.get("strong_identity_phrase", 24.0)
    strong_identity_compound_weight = scoring_rules.get("strong_identity_compound", 14.0)
    strong_identity_missing_penalty = scoring_rules.get("strong_identity_missing_penalty", 8.0)
    family_conflict_penalty = scoring_rules.get("family_conflict_penalty", 12.0)
    wearable_family_conflict_penalty = scoring_rules.get("wearable_family_conflict_penalty", 16.0)
    thermal_conflict_penalty = scoring_rules.get("thermal_conflict_penalty", 18.0)
    support_feature_conflict_penalty = scoring_rules.get("support_feature_conflict_penalty", 12.0)
    strong_wearable_mismatch_penalty = scoring_rules.get("strong_wearable_mismatch_penalty", 14.0)
    strong_identity_matches = 0

    max_score += strong_identity_weight * len(source_strong_identity_tokens)
    for token in source_strong_identity_tokens:
        attribute_name = f"identity:{token}"
        if token in proxy_identity_tokens:
            raw_score += strong_identity_weight
            matched_attributes.append(attribute_name)
            strong_identity_matches += 1
            continue

        missing_attributes.append(attribute_name)
        _append_unique(conflicting_attributes, attribute_name)
        raw_score -= strong_identity_missing_penalty

    for phrase in _STRONG_IDENTITY_PHRASES:
        if not all(token in source_identity_tokens for token in phrase):
            continue

        attribute_name = f"identity_phrase:{'_'.join(phrase)}"
        max_score += strong_identity_phrase_weight
        if all(token in proxy_identity_tokens for token in phrase):
            raw_score += strong_identity_phrase_weight
            matched_attributes.append(attribute_name)
            strong_identity_matches += 1
            continue

        missing_attributes.append(attribute_name)
        _append_unique(conflicting_attributes, attribute_name)
        raw_score -= strong_identity_missing_penalty

    if len(source_strong_identity_tokens) >= 2:
        max_score += strong_identity_compound_weight
        if strong_identity_matches >= 2:
            raw_score += strong_identity_compound_weight
            matched_attributes.append("identity_compound")
        else:
            missing_attributes.append("identity_compound")

    if source_strong_identity_tokens and strong_identity_matches == 0:
        raw_score -= family_conflict_penalty
        _append_unique(conflicting_attributes, "identity_family_mismatch")

    source_has_crew = "CREW" in source_identity_tokens
    source_has_ankle = "ANKLE" in source_identity_tokens
    source_has_trainer_liner = all(token in source_identity_tokens for token in ("TRAINER", "LINER"))
    source_has_thermal = "THERMAL" in source_identity_tokens
    proxy_has_crew = "CREW" in proxy_identity_tokens
    proxy_has_ankle = "ANKLE" in proxy_identity_tokens
    proxy_has_trainer_liner = all(token in proxy_identity_tokens for token in ("TRAINER", "LINER"))
    proxy_has_thermal = "THERMAL" in proxy_identity_tokens

    if source_has_crew and not proxy_has_crew and (proxy_has_trainer_liner or proxy_has_ankle):
        raw_score -= wearable_family_conflict_penalty
        _append_unique(conflicting_attributes, "family_conflict:crew_vs_trainer_or_ankle")

    if source_has_ankle and not proxy_has_ankle and proxy_has_trainer_liner:
        raw_score -= wearable_family_conflict_penalty
        _append_unique(conflicting_attributes, "family_conflict:ankle_vs_trainer_liner")

    if source_has_trainer_liner and not proxy_has_trainer_liner and (proxy_has_crew or proxy_has_ankle):
        raw_score -= wearable_family_conflict_penalty
        _append_unique(conflicting_attributes, "family_conflict:trainer_liner_vs_crew_or_ankle")

    if source_has_thermal and not proxy_has_thermal:
        raw_score -= thermal_conflict_penalty
        _append_unique(conflicting_attributes, "family_conflict:thermal_missing")

    for support_feature in ("ARCH", "CUSHION"):
        if support_feature in source_identity_tokens and support_feature not in proxy_identity_tokens:
            raw_score -= support_feature_conflict_penalty
            _append_unique(
                conflicting_attributes,
                f"family_conflict:{support_feature.lower()}_missing",
            )

    if (
        source_row.length_category
        and proxy_item.length_category
        and source_row.length_category != proxy_item.length_category
    ):
        raw_score -= strong_wearable_mismatch_penalty
        _append_unique(conflicting_attributes, "family_conflict:length_category_mismatch")

    proxy_only_penalty, proxy_only_conflicts = _proxy_only_identity_penalty(
        source_identity_tokens=source_identity_tokens,
        proxy_identity_tokens=proxy_identity_tokens,
        scoring_rules=scoring_rules,
    )
    raw_score -= proxy_only_penalty
    for conflict in proxy_only_conflicts:
        _append_unique(conflicting_attributes, conflict)

    token_weight = scoring_rules.get("token_overlap", 2.0) * 0.5
>>>>>>> 0bed516 (Performed: EDA on data)
    source_tokens = _tokenize(source_row.canonical_description)
    proxy_tokens = _tokenize(proxy_item.canonical_description)
    overlapping_tokens = source_tokens & proxy_tokens
    max_score += token_weight * len(source_tokens)
    raw_score += token_weight * len(overlapping_tokens)

    score = raw_score / max_score if max_score else 0.0
<<<<<<< HEAD
=======
    score = max(0.0, min(1.0, score))
>>>>>>> 0bed516 (Performed: EDA on data)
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


<<<<<<< HEAD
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
=======
def _score_gap(candidates: list[MatchCandidate]) -> float | None:
    if len(candidates) < 2:
        return None
    return round(candidates[0].score - candidates[1].score, 4)


def _score_proxies(
    source_row: ParsedSourceRow,
    proxies: list[ProxyItem],
) -> list[MatchCandidate]:
    if not proxies:
        return []
    scored_candidates = [compute_score(source_row, proxy) for proxy in proxies]
    return rank_candidates(scored_candidates)


def _has_strong_family_conflicts(candidate: MatchCandidate) -> bool:
    return any(
        conflict == "identity_family_mismatch"
        or conflict.startswith(_STRONG_FAMILY_CONFLICT_PREFIX)
        for conflict in candidate.conflicting_attributes
    )


def _build_stage_result(
    source_row: ParsedSourceRow,
    *,
    status: str,
    decision_stage: str,
    reason: str,
    top_candidates: list[MatchCandidate],
    selected_proxy: int | None,
    confidence: float,
) -> MatchResult:
    return MatchResult(
        row_id=source_row.row_id,
        status=status,
        decision_stage=decision_stage,
        selected_proxy=selected_proxy,
        confidence=confidence,
        score_gap=_score_gap(top_candidates),
        reason=reason,
        top_candidates=top_candidates,
>>>>>>> 0bed516 (Performed: EDA on data)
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

<<<<<<< HEAD
=======
    candidate_index = build_proxy_candidate_index(proxy_records)
    thresholds = _load_thresholds()
    direct_accept_threshold = thresholds.get(
        "direct_accept_threshold",
        _DEFAULT_DIRECT_ACCEPT_THRESHOLD,
    )
    family_accept_threshold = thresholds.get(
        "family_accept_threshold",
        thresholds.get("auto_accept", _DEFAULT_FAMILY_ACCEPT_THRESHOLD),
    )

>>>>>>> 0bed516 (Performed: EDA on data)
    for source_row in source_records:
        exact_proxies = exact_match(source_row, proxy_records)
        if exact_proxies:
            exact_candidates = _build_exact_match_candidates(source_row, exact_proxies)
            results.append(
<<<<<<< HEAD
                MatchResult(
                    row_id=source_row.row_id,
                    status="matched",
                    selected_proxy=exact_candidates[0].proxy_id,
                    confidence=1.0,
                    reason="Exact canonical description match.",
=======
                _build_stage_result(
                    source_row,
                    status="matched",
                    decision_stage="exact_match",
                    selected_proxy=exact_candidates[0].proxy_id,
                    confidence=1.0,
                    reason="exact_match",
>>>>>>> 0bed516 (Performed: EDA on data)
                    top_candidates=exact_candidates,
                )
            )
            continue

<<<<<<< HEAD
        clustered_proxies = cluster_filter(source_row, proxy_records)
        scored_candidates = [compute_score(source_row, proxy) for proxy in clustered_proxies]
        ranked_candidates = rank_candidates(scored_candidates)
        results.append(_build_match_result(source_row, ranked_candidates))
=======
        direct_proxies = cluster_filter(source_row, proxy_records)
        direct_candidates = _score_proxies(source_row, direct_proxies)
        if direct_candidates and direct_candidates[0].score >= direct_accept_threshold:
            results.append(
                _build_stage_result(
                    source_row,
                    status="matched",
                    decision_stage="direct_match",
                    selected_proxy=direct_candidates[0].proxy_id,
                    confidence=direct_candidates[0].score,
                    reason="direct_match",
                    top_candidates=direct_candidates,
                )
            )
            continue

        retrieval_result = retrieve_candidates_for_source(source_row, candidate_index)
        retrieved_proxies = retrieval_result.candidates
        if not retrieved_proxies:
            results.append(
                _build_stage_result(
                    source_row,
                    status="review",
                    decision_stage="review_after_family",
                    selected_proxy=None,
                    confidence=0.0,
                    reason="review_after_family",
                    top_candidates=[],
                )
            )
            continue

        family_candidates = _score_proxies(source_row, retrieved_proxies)
        top_family_candidate = family_candidates[0]
        strong_family_conflicts = _has_strong_family_conflicts(top_family_candidate)
        if top_family_candidate.score >= family_accept_threshold and not strong_family_conflicts:
            results.append(
                _build_stage_result(
                    source_row,
                    status="matched",
                    decision_stage="family_match",
                    selected_proxy=top_family_candidate.proxy_id,
                    confidence=top_family_candidate.score,
                    reason="family_match",
                    top_candidates=family_candidates,
                )
            )
            continue

        results.append(
            _build_stage_result(
                source_row,
                status="review",
                decision_stage="review_after_family",
                selected_proxy=top_family_candidate.proxy_id,
                confidence=top_family_candidate.score,
                reason="review_after_family",
                top_candidates=family_candidates,
            )
        )
>>>>>>> 0bed516 (Performed: EDA on data)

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
