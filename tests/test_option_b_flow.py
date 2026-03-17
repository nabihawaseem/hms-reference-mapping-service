from __future__ import annotations

import unittest
from unittest.mock import patch

from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.candidate_retriever import (
    build_proxy_candidate_index,
    clear_proxy_candidate_index_cache,
    retrieve_candidates_for_source,
)
from pipeline.matcher import match_rows
from pipeline.parser import parse_description
from pipeline.proxy_loader import _build_proxy_item


def _make_source_row(row_id: str, description: str) -> ParsedSourceRow:
    parsed = parse_description(description)
    return ParsedSourceRow(
        row_id=row_id,
        raw_description=description,
        canonical_description=parsed["canonical_description"],
        pack_size=parsed["pack_size"],
        color=parsed["color"],
        segment=parsed["segment"],
        length_category=parsed["length_category"],
        features=list(parsed["features"]),
        normalized_description=parsed["normalized_description"],
        tokens=list(parsed["tokens"]),
        identity_tokens=list(parsed["identity_tokens"]),
        variation_tokens=list(parsed["variation_tokens"]),
        noise_tokens=list(parsed["noise_tokens"]),
        family_signature=parsed["family_signature"],
        retrieval_keys=list(parsed["retrieval_keys"]),
    )


def _make_proxy_item(proxy_id: int, description: str) -> ProxyItem:
    parsed = parse_description(description)
    return ProxyItem(
        proxy_id=proxy_id,
        proxy_code=f"PX-{proxy_id:04d}",
        description=parsed["normalized_description"],
        canonical_description=parsed["canonical_description"],
        pack_size=parsed["pack_size"],
        color=parsed["color"],
        segment=parsed["segment"],
        length_category=parsed["length_category"],
        features=list(parsed["features"]),
        normalized_description=parsed["normalized_description"],
        tokens=list(parsed["tokens"]),
        identity_tokens=list(parsed["identity_tokens"]),
        variation_tokens=list(parsed["variation_tokens"]),
        noise_tokens=list(parsed["noise_tokens"]),
        family_signature=parsed["family_signature"],
        retrieval_keys=list(parsed["retrieval_keys"]),
    )


class OptionBFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_proxy_candidate_index_cache()

    def test_parser_produces_retrieval_support_fields(self) -> None:
        parsed = parse_description("BS 5PK WHITE SPORT TERRY TL")

        self.assertEqual(parsed["normalized_description"], "BS 5PK WHITE SPORT TERRY TRAINER LINER")
        self.assertEqual(
            parsed["tokens"],
            ["BS", "5PK", "WHITE", "SPORT", "TERRY", "TRAINER", "LINER"],
        )
        self.assertIn("5PK", parsed["identity_tokens"])
        self.assertIn("TRAINER", parsed["identity_tokens"])
        self.assertIn("LINER", parsed["identity_tokens"])
        self.assertIn("WHITE", parsed["variation_tokens"])
        self.assertIsInstance(parsed["noise_tokens"], list)
        self.assertIsNotNone(parsed["family_signature"])
        self.assertIn(parsed["family_signature"], parsed["retrieval_keys"])

    def test_parser_normalizes_abbreviations_and_promotes_strong_identity_tokens(self) -> None:
        parsed = parse_description("AS TL QTR CORE ARCH CUSHION THERMAL CREW 3PK")

        self.assertIn("ANKLE", parsed["normalized_description"])
        self.assertIn("TRAINER LINER", parsed["normalized_description"])
        self.assertIn("QUARTER", parsed["normalized_description"])
        self.assertIn("TRAINER", parsed["identity_tokens"])
        self.assertIn("LINER", parsed["identity_tokens"])
        self.assertIn("CORE", parsed["identity_tokens"])
        self.assertIn("ARCH", parsed["identity_tokens"])
        self.assertIn("CUSHION", parsed["identity_tokens"])
        self.assertIn("THERMAL", parsed["identity_tokens"])
        self.assertIn("CREW", parsed["identity_tokens"])

    def test_proxy_items_carry_aligned_retrieval_fields(self) -> None:
        description = "BS 5PK WHITE SPORT TERRY TL"
        expected = parse_description(description)
        proxy_item = _build_proxy_item(
            master_row={
                "PXITEM_ID": 101,
                "PXITEM_CD": "PX-0101",
                "PXITEM_DESC": description,
            },
            detail_rows=[],
            proxy_id_column="PXITEM_ID",
            proxy_code_column="PXITEM_CD",
            description_column_master="PXITEM_DESC",
            description_column_detail=None,
            prog_id_column=None,
            ndl_id_column=None,
            prodcatg_id_column=None,
        )

        self.assertIsNotNone(proxy_item)
        assert proxy_item is not None
        self.assertEqual(proxy_item.proxy_id, 101)
        self.assertEqual(proxy_item.proxy_code, "PX-0101")
        self.assertEqual(proxy_item.normalized_description, expected["normalized_description"])
        self.assertEqual(proxy_item.tokens, expected["tokens"])
        self.assertEqual(proxy_item.identity_tokens, expected["identity_tokens"])
        self.assertEqual(proxy_item.variation_tokens, expected["variation_tokens"])
        self.assertEqual(proxy_item.noise_tokens, expected["noise_tokens"])
        self.assertEqual(proxy_item.family_signature, expected["family_signature"])
        self.assertEqual(proxy_item.retrieval_keys, expected["retrieval_keys"])

    def test_candidate_retriever_returns_reduced_subset(self) -> None:
        source_row = _make_source_row("row-0001", "ALPHA 5PK WHITE CREW SPORT TERRY SOCKS")
        proxy_items = [
            _make_proxy_item(1, "ALPHA 5PK WHITE CREW SPORT TERRY SOCKS"),
            _make_proxy_item(2, "ALPHA 3PK WHITE CREW SPORT BASIC SOCKS"),
            _make_proxy_item(3, "BETA 10PK BLACK ANKLE WORK SOCKS"),
        ]
        candidate_index = build_proxy_candidate_index(proxy_items, force_refresh=True)

        retrieval_result = retrieve_candidates_for_source(source_row, candidate_index)
        candidate_ids = [proxy.proxy_id for proxy in retrieval_result.candidates]

        self.assertEqual(retrieval_result.retrieval_level, 1)
        self.assertEqual(retrieval_result.retrieval_path, "level1:family_signature_exact")
        self.assertEqual(candidate_ids, [1])
        self.assertLess(len(candidate_ids), len(proxy_items))

    def test_matcher_fallback_scores_only_retrieved_subset(self) -> None:
        source_row = _make_source_row("row-0002", "ALPHA 5PK WHITE THERMAL CREW CUSHION SOCKS")
        proxy_items = [
            _make_proxy_item(10, "ALPHA 5PK WHITE CREW SPORT BASIC SOCKS"),
            _make_proxy_item(11, "ALPHA 5PK WHITE CREW SPORT CLASSIC SOCKS"),
            _make_proxy_item(12, "OMEGA 10PK BLACK ANKLE HEAVY SOCKS"),
        ]
        candidate_index = build_proxy_candidate_index(proxy_items, force_refresh=True)
        retrieval_result = retrieve_candidates_for_source(source_row, candidate_index)
        retrieved_ids = {proxy.proxy_id for proxy in retrieval_result.candidates}

        self.assertLess(len(retrieved_ids), len(proxy_items))

        match_result = match_rows([source_row], proxy_items)[0]
        top_candidate_ids = {candidate.proxy_id for candidate in match_result.top_candidates}

        self.assertEqual(match_result.status, "review")
        self.assertEqual(match_result.decision_stage, "review_after_family")
        self.assertTrue(top_candidate_ids.issubset(retrieved_ids))
        self.assertNotIn(12, top_candidate_ids)
        self.assertEqual(match_result.reason, "review_after_family")

    def test_exact_match_still_short_circuits(self) -> None:
        source_row = _make_source_row("row-0003", "BETA 3PK BLACK CREW SPORT SOCKS")
        proxy_items = [
            _make_proxy_item(20, "BETA 3PK BLACK CREW SPORT SOCKS"),
            _make_proxy_item(21, "BETA 3PK BLACK CREW BASIC SOCKS"),
        ]

        match_result = match_rows([source_row], proxy_items)[0]

        self.assertEqual(match_result.status, "matched")
        self.assertEqual(match_result.decision_stage, "exact_match")
        self.assertEqual(match_result.selected_proxy, 20)
        self.assertEqual(match_result.confidence, 1.0)
        self.assertEqual(match_result.reason, "exact_match")
        self.assertTrue(match_result.top_candidates)
        self.assertEqual(match_result.top_candidates[0].score, 1.0)

    def test_direct_stage_accepts_when_score_meets_threshold(self) -> None:
        source_row = _make_source_row("row-0004", "ALPHA 5PK WHITE CREW SPORT TERRY SOCKS")
        proxy_items = [
            _make_proxy_item(30, "ALPHA 5PK WHITE CREW SPORT BASIC SOCKS"),
            _make_proxy_item(31, "ALPHA 5PK WHITE CREW SPORT CLASSIC SOCKS"),
            _make_proxy_item(32, "ALPHA 5PK WHITE CREW BASIC TERRY SOCKS"),
        ]

        match_result = match_rows([source_row], proxy_items)[0]
        self.assertEqual(match_result.status, "matched")
        self.assertEqual(match_result.decision_stage, "direct_match")
        self.assertEqual(match_result.reason, "direct_match")
        self.assertGreaterEqual(match_result.confidence, 0.85)
        self.assertGreaterEqual(len(match_result.top_candidates), 2)

    def test_strong_identity_features_reduce_cross_family_ties(self) -> None:
        source_row = _make_source_row("row-0008", "ALPHA 3PK THERMAL CREW CUSHION SOCKS")
        proxy_items = [
            _make_proxy_item(60, "ALPHA 3PK THERMAL CREW CUSHION SOCKS"),
            _make_proxy_item(61, "ALPHA 3PK BASIC CREW SPORT SOCKS"),
        ]

        match_result = match_rows([source_row], proxy_items)[0]
        self.assertTrue(match_result.top_candidates)
        self.assertEqual(match_result.top_candidates[0].proxy_id, 60)

    def test_family_stage_can_produce_match_with_configured_thresholds(self) -> None:
        source_row = _make_source_row("row-0006", "ALPHA 5PK WHITE CREW SPORT TERRY SOCKS")
        proxy_items = [
            _make_proxy_item(40, "ALPHA 5PK WHITE CREW SPORT BASIC SOCKS"),
            _make_proxy_item(41, "ALPHA 5PK BLACK CREW SPORT TERRY SOCKS"),
        ]

        with patch(
            "pipeline.matcher._load_thresholds",
            return_value={"direct_accept_threshold": 0.99, "family_accept_threshold": 0.9},
        ):
            match_result = match_rows([source_row], proxy_items)[0]

        self.assertEqual(match_result.status, "matched")
        self.assertEqual(match_result.decision_stage, "family_match")
        self.assertEqual(match_result.reason, "family_match")
        self.assertGreaterEqual(match_result.confidence, 0.9)
        self.assertTrue(match_result.top_candidates)

    def test_family_stage_conflicts_force_review(self) -> None:
        source_row = _make_source_row("row-0009", "ALPHA 5PK WHITE THERMAL CREW CUSHION SOCKS")
        proxy_items = [
            _make_proxy_item(70, "ALPHA 5PK WHITE CREW SPORT BASIC SOCKS"),
            _make_proxy_item(71, "ALPHA 5PK WHITE CREW SPORT CLASSIC SOCKS"),
        ]

        with patch(
            "pipeline.matcher._load_thresholds",
            return_value={"direct_accept_threshold": 0.85, "family_accept_threshold": 0.2},
        ):
            match_result = match_rows([source_row], proxy_items)[0]

        self.assertEqual(match_result.status, "review")
        self.assertEqual(match_result.decision_stage, "review_after_family")
        self.assertEqual(match_result.reason, "review_after_family")
        self.assertTrue(match_result.top_candidates)
        self.assertTrue(
            any(
                conflict.startswith("family_conflict:")
                for conflict in match_result.top_candidates[0].conflicting_attributes
            )
        )

    def test_single_high_candidate_can_still_auto_match(self) -> None:
        source_row = _make_source_row("row-0007", "ALPHA 5PK WHITE CREW SPORT TERRY SOCKS")
        proxy_items = [
            _make_proxy_item(50, "ALPHA 5PK BLACK CREW SPORT TERRY SOCKS"),
        ]

        match_result = match_rows([source_row], proxy_items)[0]
        self.assertEqual(match_result.status, "matched")
        self.assertEqual(match_result.decision_stage, "direct_match")
        self.assertEqual(match_result.reason, "direct_match")
        self.assertGreaterEqual(match_result.confidence, 0.9)
        self.assertIsNone(match_result.score_gap)

    def test_no_candidate_retrieval_case_is_handled_cleanly(self) -> None:
        source_row = _make_source_row("row-0005", "UNMAPPED STYLE WITHOUT CANDIDATE KEYS")
        candidate_index = build_proxy_candidate_index([], force_refresh=True)

        retrieval_result = retrieve_candidates_for_source(source_row, candidate_index)
        self.assertEqual(retrieval_result.retrieval_level, 3)
        self.assertEqual(retrieval_result.retrieval_path, "no_candidates")
        self.assertEqual(retrieval_result.candidates, [])

        match_result = match_rows([source_row], retrieval_result.candidates)[0]
        self.assertEqual(match_result.status, "review")
        self.assertEqual(match_result.decision_stage, "review_after_family")
        self.assertEqual(match_result.top_candidates, [])
        self.assertEqual(match_result.reason, "review_after_family")

    def test_compact_source_prefers_faithful_proxy_over_overspecified_proxy(self) -> None:
        source_row = _make_source_row("row-0010", "10PK WHITE AS")
        proxy_items = [
            _make_proxy_item(80, "10PK WHITE LADIES BASIC ANKLE HIGH SOCKS"),
            _make_proxy_item(81, "10PK WHITE ANKLE SPORT SOCKS"),
        ]

        match_result = match_rows([source_row], proxy_items)[0]
        self.assertEqual(match_result.status, "matched")
        self.assertEqual(match_result.decision_stage, "direct_match")
        self.assertTrue(match_result.top_candidates)
        self.assertEqual(match_result.top_candidates[0].proxy_id, 81)

        overspecified_candidate = next(
            candidate for candidate in match_result.top_candidates if candidate.proxy_id == 80
        )
        self.assertTrue(
            any(
                conflict.startswith("family_conflict:proxy_only_")
                for conflict in overspecified_candidate.conflicting_attributes
            )
        )

    def test_abbreviation_expansion_is_not_penalized_as_proxy_only_refinement(self) -> None:
        source_row = _make_source_row("row-0011", "10PK WHITE TL")
        proxy_items = [
            _make_proxy_item(90, "10PK WHITE TRAINER LINER SOCKS"),
        ]

        match_result = match_rows([source_row], proxy_items)[0]
        self.assertEqual(match_result.status, "matched")
        self.assertTrue(match_result.top_candidates)
        self.assertEqual(match_result.top_candidates[0].proxy_id, 90)
        self.assertFalse(
            any(
                conflict.startswith("family_conflict:proxy_only_refinement:")
                for conflict in match_result.top_candidates[0].conflicting_attributes
            )
        )


if __name__ == "__main__":
    unittest.main()
