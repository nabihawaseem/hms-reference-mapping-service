from __future__ import annotations

from difflib import SequenceMatcher
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from models.match_models import MatchCandidate, MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.candidate_retriever import build_proxy_candidate_index, retrieve_candidates_for_source
from pipeline.mapping_cache import (
    load_mapping_cache,
    lookup_cached_mapping,
    normalize_cache_description,
)
from pipeline.proxy_loader import (
    ProxyPlanAttributes,
    find_proxy_item_by_code,
    get_proxy_plan_attributes,
)
from utils.decorators import log_step, time_execution
from utils.logger import get_logger

_SCORING_RULES_PATH = Path(__file__).resolve().parents[1] / "config" / "scoring_rules.json"
_THRESHOLDS_PATH = Path(__file__).resolve().parents[1] / "config" / "thresholds.json"
_CLUSTER_ATTRIBUTES = ("pack_size", "segment", "length_category")
_DEFAULT_AUTOSELECT_THRESHOLD = 0.8
_DECISION_RULE_VERSION = "high_score_autoselect_v2"
_SINGLE_CANDIDATE_RULE_VERSION = "single_candidate_no_conflicts_v2"
_GAP_RULE_VERSION = "score_gap_no_conflicts_v1"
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
    {"BOY", "BOYS", "GIRL", "GIRLS", "KID", "KIDS"},
)
_SOFT_LENGTH_CATEGORY_EQUIVALENCE_GROUPS = (
    {"TRAINER", "TRAINER LINER"},
    {"TRAINER LINER", "LINER"},
)
_CACHE_DEBUG_SAMPLE_LIMIT = 5

logger = get_logger(__name__)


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


def _closest_cache_keys(
    normalized_description: str,
    cache_keys: tuple[str, ...],
    limit: int = 3,
) -> list[str]:
    if not normalized_description or not cache_keys:
        return []

    scored_keys = [
        (
            SequenceMatcher(None, normalized_description, cache_key).ratio(),
            cache_key,
        )
        for cache_key in cache_keys
    ]
    scored_keys.sort(key=lambda item: (-item[0], item[1]))
    return [cache_key for _, cache_key in scored_keys[:limit]]


def _top_score_tied(candidates: list[MatchCandidate]) -> bool:
    if len(candidates) < 2:
        return False

    top_score = candidates[0].score
    return any(candidate.score == top_score for candidate in candidates[1:])


def _decision_diagnostics(
    candidates: list[MatchCandidate],
    *,
    auto_selected_by_high_score_rule: bool,
    review_reason: str,
    threshold: float | None = None,
) -> dict[str, Any]:
    top_score = candidates[0].score if candidates else None
    second_score = candidates[1].score if len(candidates) > 1 else None
    diagnostics: dict[str, Any] = {
        "top_score": top_score,
        "second_score": second_score,
        "top_score_tied": _top_score_tied(candidates),
        "auto_selected_by_high_score_rule": auto_selected_by_high_score_rule,
        "review_reason": review_reason,
        "decision_rule_version": _DECISION_RULE_VERSION,
    }
    if threshold is not None:
        diagnostics["high_score_threshold"] = threshold
    return diagnostics


def _candidate_retrieval_debug_fields(retrieval_result: Any) -> dict[str, Any]:
    return {
        "candidate_retrieval_level": retrieval_result.retrieval_level,
        "candidate_retrieval_path": retrieval_result.retrieval_path,
        "candidate_retrieval_diagnostics": dict(retrieval_result.diagnostics),
    }


def _evaluate_high_score_autoselect(
    candidates: list[MatchCandidate],
    *,
    threshold: float,
) -> tuple[bool, dict[str, Any]]:
    if not candidates:
        return False, _decision_diagnostics(
            candidates,
            auto_selected_by_high_score_rule=False,
            review_reason="no_candidates",
            threshold=threshold,
        )

    if _top_score_tied(candidates):
        return False, _decision_diagnostics(
            candidates,
            auto_selected_by_high_score_rule=False,
            review_reason="tied_top_score",
            threshold=threshold,
        )

    top_score = candidates[0].score
    if top_score > threshold:
        return True, _decision_diagnostics(
            candidates,
            auto_selected_by_high_score_rule=True,
            review_reason="existing_rule",
            threshold=threshold,
        )

    return False, _decision_diagnostics(
        candidates,
        auto_selected_by_high_score_rule=False,
        review_reason="score_not_above_threshold",
        threshold=threshold,
    )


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


def _segments_equivalent(source_segment: str, proxy_segment: str) -> bool:
    normalized_source = _normalize_identity_token(source_segment)
    normalized_proxy = _normalize_identity_token(proxy_segment)
    if not normalized_source or not normalized_proxy:
        return False
    return normalized_proxy in _expand_identity_equivalents({normalized_source})


def _source_has_boys_girls_abbreviation(raw_description: str | None) -> bool:
    if raw_description is None:
        return False
    return bool(re.search(r"\b(?:BS|GS)\b", str(raw_description).upper()))


def _length_categories_soft_equivalent(
    source_length_category: str,
    proxy_length_category: str,
) -> bool:
    normalized_source = _normalize_identity_token(source_length_category)
    normalized_proxy = _normalize_identity_token(proxy_length_category)
    if not normalized_source or not normalized_proxy:
        return False
    if normalized_source == normalized_proxy:
        return True

    for group in _SOFT_LENGTH_CATEGORY_EQUIVALENCE_GROUPS:
        normalized_group = {_normalize_identity_token(item) for item in group}
        if normalized_source in normalized_group and normalized_proxy in normalized_group:
            return True
    return False


def _evaluate_single_candidate_autoselect(
    candidates: list[MatchCandidate],
    *,
    min_score: float,
) -> tuple[bool, dict[str, Any]]:
    diagnostics: dict[str, Any] = {
        "auto_selected_by_single_candidate_rule": False,
        "single_candidate_rule_version": _SINGLE_CANDIDATE_RULE_VERSION,
        "single_candidate_min_score": min_score,
    }
    if len(candidates) != 1:
        diagnostics["single_candidate_auto_select_reason"] = "candidate_count_not_one"
        return False, diagnostics

    top_candidate = candidates[0]
    if top_candidate.conflicting_attributes:
        diagnostics["single_candidate_auto_select_reason"] = "hard_conflicts_present"
        diagnostics["single_candidate_hard_conflicts"] = list(top_candidate.conflicting_attributes)
        return False, diagnostics

    if top_candidate.score < min_score:
        diagnostics["single_candidate_auto_select_reason"] = "below_min_score"
        diagnostics["single_candidate_hard_conflicts"] = []
        return False, diagnostics

    diagnostics["auto_selected_by_single_candidate_rule"] = True
    diagnostics["single_candidate_auto_select_reason"] = "single_candidate_no_hard_conflicts"
    diagnostics["single_candidate_hard_conflicts"] = []
    return True, diagnostics


def _evaluate_gap_autoselect(
    candidates: list[MatchCandidate],
    *,
    min_score: float,
    min_gap: float,
) -> tuple[bool, dict[str, Any]]:
    diagnostics: dict[str, Any] = {
        "auto_selected_by_gap_rule": False,
        "gap_rule_version": _GAP_RULE_VERSION,
        "gap_autoselect_min_score": min_score,
        "gap_autoselect_min_gap": min_gap,
    }
    if len(candidates) < 2:
        diagnostics["gap_auto_select_reason"] = "not_enough_candidates"
        return False, diagnostics
    if _top_score_tied(candidates):
        diagnostics["gap_auto_select_reason"] = "tied_top_score"
        return False, diagnostics

    top_candidate = candidates[0]
    second_candidate = candidates[1]
    score_gap = round(top_candidate.score - second_candidate.score, 4)
    diagnostics["gap_auto_select_score_gap"] = score_gap
    if top_candidate.score < min_score:
        diagnostics["gap_auto_select_reason"] = "below_min_score"
        return False, diagnostics
    if score_gap < min_gap:
        diagnostics["gap_auto_select_reason"] = "gap_too_small"
        return False, diagnostics
    if top_candidate.conflicting_attributes:
        diagnostics["gap_auto_select_reason"] = "hard_conflicts_present"
        diagnostics["gap_auto_select_hard_conflicts"] = list(top_candidate.conflicting_attributes)
        return False, diagnostics

    diagnostics["auto_selected_by_gap_rule"] = True
    diagnostics["gap_auto_select_reason"] = "clear_top_candidate_no_hard_conflicts"
    diagnostics["gap_auto_select_hard_conflicts"] = []
    return True, diagnostics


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
    source_has_segment_abbreviation = _source_has_boys_girls_abbreviation(
        source_row.raw_description
    )

    for attribute in _CLUSTER_ATTRIBUTES:
        if attribute == "segment" and source_has_segment_abbreviation:
            # BS/GS rows often resolve to either explicit BOYS/GIRLS or broader KIDS.
            # Avoid narrowing to one audience bucket too early.
            continue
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

    length_category_weight = scoring_rules.get("length_category", 25.0)
    wearable_length_bonus = scoring_rules.get("wearable_length_bonus", 12.0)
    length_category_soft_match_ratio = scoring_rules.get("length_category_soft_match_ratio", 0.72)
    segment_soft_match_ratio = scoring_rules.get("segment_soft_match_ratio", 0.7)
    attribute_weights = {
        "pack_size": scoring_rules.get("pack_size", 30.0),
        "length_category": length_category_weight + wearable_length_bonus,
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
        if attribute == "segment" and _segments_equivalent(source_value, proxy_value):
            raw_score += weight * segment_soft_match_ratio
            matched_attributes.append("segment_soft")
            continue
        if attribute == "length_category" and _length_categories_soft_equivalent(
            str(source_value),
            str(proxy_value),
        ):
            raw_score += weight * length_category_soft_match_ratio
            matched_attributes.append("length_category_soft")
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
    trainer_liner_soft_identity_ratio = scoring_rules.get("trainer_liner_soft_identity_ratio", 0.5)
    trainer_liner_soft_phrase_ratio = scoring_rules.get("trainer_liner_soft_phrase_ratio", 0.4)
    strong_identity_matches = 0
    source_has_trainer_liner = all(token in source_identity_tokens for token in ("TRAINER", "LINER"))
    proxy_has_trainer = "TRAINER" in proxy_identity_tokens
    proxy_has_crew = "CREW" in proxy_identity_tokens
    proxy_has_ankle = "ANKLE" in proxy_identity_tokens

    max_score += strong_identity_weight * len(source_strong_identity_tokens)
    for token in source_strong_identity_tokens:
        attribute_name = f"identity:{token}"
        if token in proxy_identity_tokens:
            raw_score += strong_identity_weight
            matched_attributes.append(attribute_name)
            strong_identity_matches += 1
            continue

        if (
            token == "LINER"
            and source_has_trainer_liner
            and proxy_has_trainer
            and not (proxy_has_crew or proxy_has_ankle)
        ):
            raw_score += strong_identity_weight * trainer_liner_soft_identity_ratio
            matched_attributes.append("identity:LINER_soft")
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

        if (
            phrase == ("TRAINER", "LINER")
            and source_has_trainer_liner
            and proxy_has_trainer
            and not (proxy_has_crew or proxy_has_ankle)
        ):
            raw_score += strong_identity_phrase_weight * trainer_liner_soft_phrase_ratio
            matched_attributes.append("identity_phrase:TRAINER_LINER_soft")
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
    source_has_thermal = "THERMAL" in source_identity_tokens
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
        and not _length_categories_soft_equivalent(
            source_row.length_category,
            proxy_item.length_category,
        )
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
    source_tokens = _tokenize(source_row.canonical_description)
    proxy_tokens = _tokenize(proxy_item.canonical_description)
    overlapping_tokens = source_tokens & proxy_tokens
    max_score += token_weight * len(source_tokens)
    raw_score += token_weight * len(overlapping_tokens)

    score = raw_score / max_score if max_score else 0.0
    score = max(0.0, min(1.0, score))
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


def _build_stage_result(
    source_row: ParsedSourceRow,
    *,
    status: str,
    decision_stage: str,
    match_type: str | None = None,
    reason: str,
    top_candidates: list[MatchCandidate],
    selected_proxy: int | None,
    confidence: float,
    debug_fields: dict[str, Any] | None = None,
) -> MatchResult:
    return MatchResult(
        row_id=source_row.row_id,
        status=status,
        decision_stage=decision_stage,
        match_type=match_type or decision_stage,
        selected_proxy=selected_proxy,
        confidence=confidence,
        score_gap=_score_gap(top_candidates),
        reason=reason,
        top_candidates=top_candidates,
        debug_fields=debug_fields or {},
    )


def _enrichment_debug_fields(
    *,
    attempted: bool,
    status: str,
    gen_ids: list[int],
    ndl_ids: list[int],
    prodcatg_ids: list[int],
    pxitem_code: str | None,
) -> dict[str, Any]:
    return {
        "enrichment_attempted": attempted,
        "enrichment_status": status,
        "enrichment_gen_ids": list(gen_ids),
        "enrichment_ndl_ids": list(ndl_ids),
        "enrichment_prodcatg_ids": list(prodcatg_ids),
        "enrichment_pxitem_code": pxitem_code,
    }


def _apply_proxy_plan_enrichment(
    match_result: MatchResult,
    *,
    proxy_lookup: dict[int, ProxyItem],
    enrichment_cache: dict[str, ProxyPlanAttributes],
) -> MatchResult:
    if match_result.status != "matched" or match_result.selected_proxy is None:
        debug_fields = {
            **match_result.debug_fields,
            **_enrichment_debug_fields(
                attempted=False,
                status="not_attempted",
                gen_ids=[],
                ndl_ids=[],
                prodcatg_ids=[],
                pxitem_code=None,
            ),
        }
        return match_result.model_copy(
            update={
                "gen_id": None,
                "ndl_id": None,
                "prodcatg_id": None,
                "gen_ids": [],
                "ndl_ids": [],
                "prodcatg_ids": [],
                "enrichment_attempted": False,
                "enrichment_status": "not_attempted",
                "enrichment_pxitem_code": None,
                "debug_fields": debug_fields,
            }
        )

    selected_proxy = proxy_lookup.get(match_result.selected_proxy)
    pxitem_code = selected_proxy.proxy_code if selected_proxy is not None else None
    if not pxitem_code:
        debug_fields = {
            **match_result.debug_fields,
            **_enrichment_debug_fields(
                attempted=False,
                status="not_found",
                gen_ids=[],
                ndl_ids=[],
                prodcatg_ids=[],
                pxitem_code=None,
            ),
        }
        return match_result.model_copy(
            update={
                "gen_id": None,
                "ndl_id": None,
                "prodcatg_id": None,
                "gen_ids": [],
                "ndl_ids": [],
                "prodcatg_ids": [],
                "enrichment_attempted": False,
                "enrichment_status": "not_found",
                "enrichment_pxitem_code": None,
                "debug_fields": debug_fields,
            }
        )

    normalized_pxitem_code = pxitem_code.strip().upper()
    attributes = enrichment_cache.get(normalized_pxitem_code)
    if attributes is None:
        attributes = get_proxy_plan_attributes(normalized_pxitem_code)
        enrichment_cache[normalized_pxitem_code] = attributes

    debug_fields = {
        **match_result.debug_fields,
        **_enrichment_debug_fields(
            attempted=True,
            status=attributes.enrichment_status,
            gen_ids=attributes.gen_ids,
            ndl_ids=attributes.ndl_ids,
            prodcatg_ids=attributes.prodcatg_ids,
            pxitem_code=normalized_pxitem_code,
        ),
    }
    return match_result.model_copy(
        update={
            "gen_id": attributes.gen_id,
            "ndl_id": attributes.ndl_id,
            "prodcatg_id": attributes.prodcatg_id,
            "gen_ids": list(attributes.gen_ids),
            "ndl_ids": list(attributes.ndl_ids),
            "prodcatg_ids": list(attributes.prodcatg_ids),
            "enrichment_attempted": True,
            "enrichment_status": attributes.enrichment_status,
            "enrichment_pxitem_code": normalized_pxitem_code,
            "debug_fields": debug_fields,
        }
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

    mapping_cache = load_mapping_cache()
    cache_keys = tuple(mapping_cache.lookup_by_description.keys())
    logger.info(
        "Cache diagnostics: loaded cache source '%s' with %d mappings.",
        mapping_cache.loaded_path,
        mapping_cache.mapping_count,
    )
    logger.info(
        "Cache diagnostics: first normalized cache keys (max %d): %s",
        _CACHE_DEBUG_SAMPLE_LIMIT,
        list(cache_keys[:_CACHE_DEBUG_SAMPLE_LIMIT]),
    )
    logger.info(
        "Cache diagnostics: lookup input field is ParsedSourceRow.raw_description."
    )
    for index, sample_row in enumerate(source_records[:_CACHE_DEBUG_SAMPLE_LIMIT], start=1):
        logger.info(
            "Cache diagnostics: input sample %d (%s) -> %s",
            index,
            sample_row.row_id,
            sample_row.raw_description,
        )

    candidate_index = None
    proxy_lookup = {proxy_item.proxy_id: proxy_item for proxy_item in proxy_records}
    enrichment_cache: dict[str, ProxyPlanAttributes] = {}
    thresholds = _load_thresholds()
    default_autoselect_threshold = float(
        thresholds.get("high_score_autoselect_threshold", _DEFAULT_AUTOSELECT_THRESHOLD)
    )
    direct_accept_threshold = float(
        thresholds.get("direct_accept_threshold", default_autoselect_threshold)
    )
    family_accept_threshold = float(
        thresholds.get("family_accept_threshold", default_autoselect_threshold)
    )
    single_candidate_min_score = float(thresholds.get("single_candidate_min_score", 0.65))
    gap_autoselect_min_score = float(thresholds.get("gap_autoselect_min_score", 0.8))
    gap_autoselect_min_gap = float(thresholds.get("gap_autoselect_min_gap", 0.08))

    for row_index, source_row in enumerate(source_records):
        raw_description = source_row.raw_description
        source_has_segment_abbreviation = _source_has_boys_girls_abbreviation(raw_description)

        # Step 1: attempt direct scoring path first (pre-check only).
        direct_proxies = cluster_filter(source_row, proxy_records)
        direct_candidates = _score_proxies(source_row, direct_proxies)
        should_auto_select_direct, direct_decision_debug = _evaluate_high_score_autoselect(
            direct_candidates,
            threshold=direct_accept_threshold,
        )
        should_gap_select_direct, direct_gap_debug = _evaluate_gap_autoselect(
            direct_candidates,
            min_score=gap_autoselect_min_score,
            min_gap=gap_autoselect_min_gap,
        )
        should_single_select_direct, direct_single_debug = _evaluate_single_candidate_autoselect(
            direct_candidates,
            min_score=single_candidate_min_score,
        )
        direct_decision_debug = {
            **direct_decision_debug,
            **direct_gap_debug,
            **direct_single_debug,
        }
        direct_auto_selected = (
            should_auto_select_direct
            or should_gap_select_direct
            or should_single_select_direct
        )
        direct_top_candidate = direct_candidates[0] if direct_candidates else None

        # Step 2: attempt cache lookup.
        normalized_cache_key = normalize_cache_description(raw_description)
        cached_mapping = lookup_cached_mapping(mapping_cache, raw_description)
        cache_hit = cached_mapping is not None
        closest_keys = _closest_cache_keys(normalized_cache_key, cache_keys)
        row_cache_debug_fields: dict[str, Any] = {
            "cache_lookup_attempted": True,
            "cache_lookup_key": normalized_cache_key,
            "cache_hit": cache_hit,
            "cache_loaded_path": mapping_cache.loaded_path,
            "source_has_segment_abbreviation": source_has_segment_abbreviation,
            "direct_precheck_auto_selected": direct_auto_selected,
            "direct_precheck_top_score": (
                direct_top_candidate.score if direct_top_candidate is not None else None
            ),
            "direct_precheck_top_proxy_id": (
                direct_top_candidate.proxy_id if direct_top_candidate is not None else None
            ),
        }
        if row_index < _CACHE_DEBUG_SAMPLE_LIMIT:
            logger.info(
                "Cache diagnostics row %s: raw='%s' | normalized='%s' | "
                "lookup_attempted=True | key_exists=%s | closest_keys=%s | "
                "direct_precheck_auto_selected=%s | direct_precheck_top_score=%s",
                source_row.row_id,
                raw_description,
                normalized_cache_key,
                cache_hit,
                closest_keys,
                direct_auto_selected,
                (direct_top_candidate.score if direct_top_candidate is not None else None),
            )

        # Step 3 decision logic:
        #  - cache overrides direct (business-approved authority)
        #  - else direct auto-select
        #  - else family/review fallback
        if cached_mapping is not None:
            selected_proxy = find_proxy_item_by_code(
                cached_mapping.proxy_code,
                proxy_items=proxy_records,
            )
            if selected_proxy is None:
                raise ValueError(
                    "Cache lookup matched source description "
                    f"'{source_row.raw_description}' (row '{source_row.row_id}') "
                    f"to proxy code '{cached_mapping.proxy_code}', but that proxy code "
                    "was not found via the canonical proxy loader path."
                )

            cached_candidate = MatchCandidate(
                row_id=source_row.row_id,
                proxy_id=selected_proxy.proxy_id,
                score=1.0,
                rank=1,
                matched_attributes=[
                    "cache_lookup",
                    "proxy_code",
                    f"hms_description:{cached_mapping.hms_description}",
                ],
                missing_attributes=[],
                conflicting_attributes=[],
            )
            stage_result = _build_stage_result(
                source_row,
                status="matched",
                decision_stage="cache_match",
                match_type="cache_match",
                selected_proxy=selected_proxy.proxy_id,
                confidence=1.0,
                reason="cache_match",
                top_candidates=[cached_candidate],
                debug_fields={
                    **row_cache_debug_fields,
                    **direct_decision_debug,
                    **_decision_diagnostics(
                        [cached_candidate],
                        auto_selected_by_high_score_rule=False,
                        review_reason="existing_rule",
                    ),
                    "cache_source": "public.primark_proxy",
                    "matched_pdf_description": cached_mapping.pdf_description,
                    "matched_hms_description": cached_mapping.hms_description,
                    "proxy_code": cached_mapping.proxy_code,
                    "cache_override_applied": True,
                },
            )
            results.append(
                _apply_proxy_plan_enrichment(
                    stage_result,
                    proxy_lookup=proxy_lookup,
                    enrichment_cache=enrichment_cache,
                )
            )
            continue

        if direct_auto_selected:
            resolved_reason = (
                "direct_match"
                if should_auto_select_direct
                else ("direct_match_gap" if should_gap_select_direct else "direct_match_single_candidate")
            )
            stage_result = _build_stage_result(
                source_row,
                status="matched",
                decision_stage="direct_match",
                selected_proxy=direct_candidates[0].proxy_id,
                confidence=direct_candidates[0].score,
                reason=resolved_reason,
                top_candidates=direct_candidates,
                debug_fields={
                    **row_cache_debug_fields,
                    **direct_decision_debug,
                },
            )
            results.append(
                _apply_proxy_plan_enrichment(
                    stage_result,
                    proxy_lookup=proxy_lookup,
                    enrichment_cache=enrichment_cache,
                )
            )
            continue

        if candidate_index is None:
            candidate_index = build_proxy_candidate_index(proxy_records)
        retrieval_result = retrieve_candidates_for_source(source_row, candidate_index)
        retrieval_debug_fields = _candidate_retrieval_debug_fields(retrieval_result)
        retrieved_proxies = retrieval_result.candidates
        if not retrieved_proxies:
            logger.warning(
                "No proxy candidates retrieved for row %s. raw='%s' normalized='%s' "
                "catalog_size=%d retrieval_path=%s diagnostics=%s",
                source_row.row_id,
                raw_description,
                source_row.normalized_description,
                len(proxy_records),
                retrieval_result.retrieval_path,
                retrieval_result.diagnostics,
            )
            stage_result = _build_stage_result(
                source_row,
                status="review",
                decision_stage="review",
                selected_proxy=None,
                confidence=0.0,
                reason="review_after_family",
                top_candidates=[],
                debug_fields={
                    **row_cache_debug_fields,
                    **direct_decision_debug,
                    **retrieval_debug_fields,
                    **_decision_diagnostics(
                        [],
                        auto_selected_by_high_score_rule=False,
                        review_reason="no_candidates",
                    ),
                },
            )
            results.append(
                _apply_proxy_plan_enrichment(
                    stage_result,
                    proxy_lookup=proxy_lookup,
                    enrichment_cache=enrichment_cache,
                )
            )
            continue

        family_candidates = _score_proxies(source_row, retrieved_proxies)
        should_auto_select_family, family_decision_debug = _evaluate_high_score_autoselect(
            family_candidates,
            threshold=family_accept_threshold,
        )
        should_gap_select_family, family_gap_debug = _evaluate_gap_autoselect(
            family_candidates,
            min_score=gap_autoselect_min_score,
            min_gap=gap_autoselect_min_gap,
        )
        should_single_select_family, family_single_candidate_debug = (
            _evaluate_single_candidate_autoselect(
                family_candidates,
                min_score=single_candidate_min_score,
            )
        )
        family_decision_debug = {
            **family_decision_debug,
            **family_gap_debug,
            **family_single_candidate_debug,
        }
        top_family_candidate = family_candidates[0]
        if should_auto_select_family or should_gap_select_family or should_single_select_family:
            resolved_reason = (
                "family_match"
                if should_auto_select_family
                else (
                    "family_match_gap"
                    if should_gap_select_family
                    else "family_match_single_candidate"
                )
            )
            stage_result = _build_stage_result(
                source_row,
                status="matched",
                decision_stage="family_match",
                selected_proxy=top_family_candidate.proxy_id,
                confidence=top_family_candidate.score,
                reason=resolved_reason,
                top_candidates=family_candidates,
                debug_fields={
                    **row_cache_debug_fields,
                    **retrieval_debug_fields,
                    **family_decision_debug,
                },
            )
            results.append(
                _apply_proxy_plan_enrichment(
                    stage_result,
                    proxy_lookup=proxy_lookup,
                    enrichment_cache=enrichment_cache,
                )
            )
            continue

        stage_result = _build_stage_result(
            source_row,
            status="review",
            decision_stage="review",
            selected_proxy=top_family_candidate.proxy_id,
            confidence=top_family_candidate.score,
            reason="review_after_family",
            top_candidates=family_candidates,
            debug_fields={
                **row_cache_debug_fields,
                **direct_decision_debug,
                **retrieval_debug_fields,
                **family_decision_debug,
            },
        )
        results.append(
            _apply_proxy_plan_enrichment(
                stage_result,
                proxy_lookup=proxy_lookup,
                enrichment_cache=enrichment_cache,
            )
        )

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
