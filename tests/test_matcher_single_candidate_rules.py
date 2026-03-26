from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.candidate_retriever import (
    build_proxy_candidate_index,
    retrieve_candidates_for_source,
)
from pipeline.mapping_cache import MappedDataCache
from pipeline.matcher import (
    _evaluate_gap_autoselect,
    _evaluate_single_candidate_autoselect,
    cluster_filter,
    compute_score,
    match_rows,
)
from pipeline.proxy_loader import ProxyPlanAttributes
from models.match_models import MatchCandidate


def _make_source_row(
    *,
    row_id: str,
    raw_description: str,
    canonical_description: str,
    pack_size: str | None = None,
    color: str | None = None,
    segment: str | None = None,
    features: list[str] | None = None,
    identity_tokens: list[str] | None = None,
) -> ParsedSourceRow:
    return ParsedSourceRow(
        row_id=row_id,
        raw_description=raw_description,
        canonical_description=canonical_description,
        pack_size=pack_size,
        color=color,
        segment=segment,
        length_category=None,
        features=list(features or []),
        normalized_description=canonical_description,
        tokens=canonical_description.split(),
        identity_tokens=list(identity_tokens or []),
        variation_tokens=[],
        noise_tokens=[],
        family_signature=None,
        retrieval_keys=[],
    )


def _make_proxy_item(
    *,
    proxy_id: int,
    proxy_code: str,
    canonical_description: str,
    pack_size: str | None = None,
    color: str | None = None,
    segment: str | None = None,
    features: list[str] | None = None,
    identity_tokens: list[str] | None = None,
) -> ProxyItem:
    return ProxyItem(
        proxy_id=proxy_id,
        proxy_code=proxy_code,
        description=canonical_description,
        canonical_description=canonical_description,
        pack_size=pack_size,
        color=color,
        segment=segment,
        length_category=None,
        features=list(features or []),
        normalized_description=canonical_description,
        tokens=canonical_description.split(),
        identity_tokens=list(identity_tokens or []),
        variation_tokens=[],
        noise_tokens=[],
        family_signature=None,
        retrieval_keys=[],
    )


def _empty_mapping_cache() -> MappedDataCache:
    return MappedDataCache(
        customer_id=1,
        customer_name="ACME",
        generated_from="unit_test",
        mapping_count=0,
        duplicates_exist=False,
        loaded_path="C:/tmp/mapped_data.json",
        lookup_by_description={},
    )


class MatcherSingleCandidateRuleTests(unittest.TestCase):
    def test_compute_score_treats_boys_and_kids_segments_as_equivalent(self) -> None:
        source_row = _make_source_row(
            row_id="row-segment-01",
            raw_description="BS 5PK BLACK INVISIBLE",
            canonical_description="BOYS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="BOYS",
            features=["INVISIBLE"],
            identity_tokens=["BOYS", "INVISIBLE"],
        )
        proxy_item = _make_proxy_item(
            proxy_id=3522,
            proxy_code="PX-003522",
            canonical_description="KIDS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="KIDS",
            features=["INVISIBLE"],
            identity_tokens=["KIDS", "INVISIBLE"],
        )

        candidate = compute_score(source_row, proxy_item)

        self.assertIn("segment_soft", candidate.matched_attributes)
        self.assertNotIn("segment", candidate.conflicting_attributes)

    def test_compute_score_prefers_exact_segment_over_soft_segment_equivalence(self) -> None:
        source_row = _make_source_row(
            row_id="row-segment-02",
            raw_description="BS 5PK BLACK INVISIBLE",
            canonical_description="BOYS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="BOYS",
            features=["INVISIBLE"],
            identity_tokens=["BOYS", "INVISIBLE"],
        )
        exact_segment_proxy = _make_proxy_item(
            proxy_id=4001,
            proxy_code="PX-004001",
            canonical_description="BOYS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="BOYS",
            features=["INVISIBLE"],
            identity_tokens=["BOYS", "INVISIBLE"],
        )
        soft_segment_proxy = _make_proxy_item(
            proxy_id=4002,
            proxy_code="PX-004002",
            canonical_description="KIDS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="KIDS",
            features=["INVISIBLE"],
            identity_tokens=["KIDS", "INVISIBLE"],
        )

        exact_candidate = compute_score(source_row, exact_segment_proxy)
        soft_candidate = compute_score(source_row, soft_segment_proxy)

        self.assertIn("segment", exact_candidate.matched_attributes)
        self.assertNotIn("segment_soft", exact_candidate.matched_attributes)
        self.assertIn("segment_soft", soft_candidate.matched_attributes)
        self.assertGreater(exact_candidate.score, soft_candidate.score)

    def test_cluster_filter_skips_segment_narrowing_for_bs_or_gs_rows(self) -> None:
        source_row = _make_source_row(
            row_id="row-cluster-01",
            raw_description="BS 5PK BLACK INVISIBLE",
            canonical_description="BOYS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="BOYS",
            identity_tokens=["BOYS", "INVISIBLE"],
        )
        boys_proxy = _make_proxy_item(
            proxy_id=5001,
            proxy_code="PX-005001",
            canonical_description="BOYS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="BOYS",
            identity_tokens=["BOYS", "INVISIBLE"],
        )
        kids_proxy = _make_proxy_item(
            proxy_id=5002,
            proxy_code="PX-005002",
            canonical_description="KIDS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="KIDS",
            identity_tokens=["KIDS", "INVISIBLE"],
        )

        clustered = cluster_filter(source_row, [boys_proxy, kids_proxy])
        clustered_ids = {item.proxy_id for item in clustered}
        self.assertEqual(clustered_ids, {5001, 5002})

    def test_candidate_retriever_skips_segment_structured_filter_for_bs_or_gs_rows(self) -> None:
        source_row = _make_source_row(
            row_id="row-retrieval-01",
            raw_description="BS 5PK BLACK INVISIBLE",
            canonical_description="BOYS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="BOYS",
            identity_tokens=[],
        )
        source_row = source_row.model_copy(
            update={
                "family_signature": None,
                "retrieval_keys": [],
                "length_category": None,
            }
        )

        boys_proxy = _make_proxy_item(
            proxy_id=6001,
            proxy_code="PX-006001",
            canonical_description="BOYS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="BOYS",
            identity_tokens=[],
        )
        kids_proxy = _make_proxy_item(
            proxy_id=6002,
            proxy_code="PX-006002",
            canonical_description="KIDS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="KIDS",
            identity_tokens=[],
        )
        for proxy in (boys_proxy, kids_proxy):
            proxy.family_signature = None
            proxy.retrieval_keys = []
            proxy.length_category = None

        candidate_index = build_proxy_candidate_index([boys_proxy, kids_proxy], use_cache=False)
        retrieval = retrieve_candidates_for_source(source_row, candidate_index)
        retrieved_ids = {item.proxy_id for item in retrieval.candidates}

        self.assertEqual(retrieved_ids, {6001, 6002})
        self.assertNotIn("segment", retrieval.diagnostics.get("structured_filters", {}))

    def test_match_rows_auto_selects_single_family_candidate_without_conflicts(self) -> None:
        source_row = _make_source_row(
            row_id="row-family-01",
            raw_description="BS 5PK BLACK INVISIBLE EXTRA",
            canonical_description="BOYS 5PK BLACK INVISIBLE EXTRA",
            pack_size="5PK",
            color="BLACK",
            features=["INVISIBLE", "EXTRA"],
            identity_tokens=["BOYS", "INVISIBLE"],
        )
        proxy_item = _make_proxy_item(
            proxy_id=3522,
            proxy_code="PX-003522",
            canonical_description="KIDS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            features=["INVISIBLE"],
            identity_tokens=["KIDS", "INVISIBLE"],
        )

        with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_mapping_cache()), patch(
            "pipeline.matcher.exact_match",
            return_value=[],
        ), patch(
            "pipeline.matcher.cluster_filter",
            return_value=[],
        ), patch(
            "pipeline.matcher.build_proxy_candidate_index",
            return_value=object(),
        ), patch(
            "pipeline.matcher.retrieve_candidates_for_source",
            return_value=SimpleNamespace(candidates=[proxy_item]),
        ), patch(
            "pipeline.matcher.get_proxy_plan_attributes",
            return_value=ProxyPlanAttributes(enrichment_status="not_found"),
        ):
            result = match_rows([source_row], [proxy_item])[0]

        self.assertEqual(result.status, "matched")
        self.assertEqual(result.decision_stage, "family_match")
        self.assertEqual(result.reason, "family_match_single_candidate")
        self.assertEqual(result.selected_proxy, 3522)
        self.assertLess(result.confidence, 0.9)
        self.assertTrue(result.debug_fields["auto_selected_by_single_candidate_rule"])
        self.assertEqual(
            result.debug_fields["single_candidate_auto_select_reason"],
            "single_candidate_no_hard_conflicts",
        )
        self.assertFalse(result.debug_fields["auto_selected_by_high_score_rule"])

    def test_match_rows_keeps_single_family_candidate_in_review_when_conflicting(self) -> None:
        source_row = _make_source_row(
            row_id="row-family-02",
            raw_description="BS 5PK BLACK INVISIBLE",
            canonical_description="BOYS 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="BOYS",
            features=["INVISIBLE"],
            identity_tokens=["BOYS", "INVISIBLE"],
        )
        proxy_item = _make_proxy_item(
            proxy_id=9999,
            proxy_code="PX-009999",
            canonical_description="LADIES 5PK BLACK INVISIBLE",
            pack_size="5PK",
            color="BLACK",
            segment="LADIES",
            features=["INVISIBLE"],
            identity_tokens=["LADIES", "INVISIBLE"],
        )

        with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_mapping_cache()), patch(
            "pipeline.matcher.exact_match",
            return_value=[],
        ), patch(
            "pipeline.matcher.cluster_filter",
            return_value=[],
        ), patch(
            "pipeline.matcher.build_proxy_candidate_index",
            return_value=object(),
        ), patch(
            "pipeline.matcher.retrieve_candidates_for_source",
            return_value=SimpleNamespace(candidates=[proxy_item]),
        ), patch(
            "pipeline.matcher.get_proxy_plan_attributes",
            return_value=ProxyPlanAttributes(enrichment_status="not_found"),
        ):
            result = match_rows([source_row], [proxy_item])[0]

        self.assertEqual(result.status, "review")
        self.assertEqual(result.decision_stage, "review_after_family")
        self.assertEqual(result.reason, "review_after_family")
        self.assertEqual(result.selected_proxy, 9999)
        self.assertFalse(result.debug_fields["auto_selected_by_single_candidate_rule"])
        self.assertEqual(
            result.debug_fields["single_candidate_auto_select_reason"],
            "hard_conflicts_present",
        )
        self.assertIn("segment", result.top_candidates[0].conflicting_attributes)

    def test_compute_score_soft_matches_trainer_liner_to_trainer(self) -> None:
        source_row = _make_source_row(
            row_id="row-soft-01",
            raw_description="BS 5PK SPORT TERRY TRAINER LINER WHITE",
            canonical_description="BOYS 5PK SPORT TERRY TRAINER LINER WHITE",
            pack_size="5PK",
            color="WHITE",
            segment="BOYS",
            features=["SPORT", "TERRY"],
            identity_tokens=["BOYS", "TRAINER", "LINER"],
        )
        proxy_item = _make_proxy_item(
            proxy_id=681,
            proxy_code="PX-000681",
            canonical_description="BOYS TRAINER SOCKS 5PK",
            pack_size="5PK",
            color=None,
            segment="BOYS",
            features=[],
            identity_tokens=["BOYS", "TRAINER"],
        )

        candidate = compute_score(source_row, proxy_item)

        self.assertNotIn("identity:LINER", candidate.conflicting_attributes)
        self.assertIn("identity:LINER_soft", candidate.matched_attributes)
        self.assertIn("identity_phrase:TRAINER_LINER_soft", candidate.matched_attributes)
        self.assertNotIn("family_conflict:length_category_mismatch", candidate.conflicting_attributes)

    def test_gap_autoselect_requires_clear_lead_and_no_conflicts(self) -> None:
        candidates = [
            MatchCandidate(
                row_id="r1",
                proxy_id=1,
                score=0.83,
                rank=1,
                matched_attributes=["pack_size", "segment"],
                missing_attributes=[],
                conflicting_attributes=[],
            ),
            MatchCandidate(
                row_id="r1",
                proxy_id=2,
                score=0.69,
                rank=2,
                matched_attributes=["pack_size"],
                missing_attributes=[],
                conflicting_attributes=[],
            ),
        ]
        should_autoselect, debug = _evaluate_gap_autoselect(
            candidates,
            min_score=0.8,
            min_gap=0.08,
        )
        self.assertTrue(should_autoselect)
        self.assertTrue(debug["auto_selected_by_gap_rule"])
        self.assertEqual(debug["gap_auto_select_reason"], "clear_top_candidate_no_hard_conflicts")

    def test_single_candidate_autoselect_applies_min_score_guard(self) -> None:
        low_score_candidate = MatchCandidate(
            row_id="r2",
            proxy_id=4,
            score=0.41,
            rank=1,
            matched_attributes=["pack_size"],
            missing_attributes=["feature:SPORT"],
            conflicting_attributes=[],
        )
        should_autoselect, debug = _evaluate_single_candidate_autoselect(
            [low_score_candidate],
            min_score=0.65,
        )
        self.assertFalse(should_autoselect)
        self.assertEqual(debug["single_candidate_auto_select_reason"], "below_min_score")


if __name__ == "__main__":
    unittest.main()
