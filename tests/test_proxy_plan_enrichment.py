from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from models.match_models import MatchCandidate
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.mapping_cache import CachedMappingEntry, MappedDataCache, normalize_cache_description
from pipeline.matcher import match_rows
from pipeline.parser import parse_description
from pipeline.proxy_loader import ProxyPlanAttributes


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


def _make_proxy_item(proxy_id: int, description: str, proxy_code: str) -> ProxyItem:
    parsed = parse_description(description)
    return ProxyItem(
        proxy_id=proxy_id,
        proxy_code=proxy_code,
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


def _candidate(row_id: str, proxy_id: int, score: float, rank: int) -> MatchCandidate:
    return MatchCandidate(
        row_id=row_id,
        proxy_id=proxy_id,
        score=score,
        rank=rank,
        matched_attributes=[],
        missing_attributes=[],
        conflicting_attributes=[],
    )


def _empty_cache() -> MappedDataCache:
    return MappedDataCache(
        customer_id=1,
        customer_name="ACME",
        generated_from="unit_test",
        mapping_count=0,
        duplicates_exist=False,
        loaded_path="C:/tmp/mapped_data.json",
        lookup_by_description={},
    )


class ProxyPlanEnrichmentTests(unittest.TestCase):
    def test_selected_proxy_with_single_unique_gen_id_is_accepted(self) -> None:
        source_row = _make_source_row("row-enrich-01", "BETA 3PK BLACK CREW SPORT SOCKS")
        proxy_items = [
            _make_proxy_item(20, "BETA 3PK BLACK CREW SPORT SOCKS", proxy_code="PX-0020"),
        ]
        resolved_attributes = ProxyPlanAttributes(
            gen_id=2,
            ndl_id=14,
            prodcatg_id=1,
            gen_ids=[2],
            ndl_ids=[14],
            prodcatg_ids=[1],
            enrichment_status="accepted",
        )

        with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_cache()), patch(
            "pipeline.matcher.get_proxy_plan_attributes",
            return_value=resolved_attributes,
        ) as enrichment_mock:
            match_result = match_rows([source_row], proxy_items)[0]

        self.assertEqual(match_result.status, "matched")
        self.assertEqual(match_result.decision_stage, "exact_match")
        self.assertEqual(match_result.selected_proxy, 20)
        self.assertEqual(match_result.gen_id, 2)
        self.assertEqual(match_result.ndl_id, 14)
        self.assertEqual(match_result.prodcatg_id, 1)
        self.assertEqual(match_result.gen_ids, [2])
        self.assertEqual(match_result.ndl_ids, [14])
        self.assertEqual(match_result.prodcatg_ids, [1])
        self.assertTrue(match_result.enrichment_attempted)
        self.assertEqual(match_result.enrichment_status, "accepted")
        self.assertEqual(match_result.enrichment_pxitem_code, "PX-0020")
        self.assertEqual(match_result.debug_fields["enrichment_status"], "accepted")
        self.assertEqual(match_result.debug_fields["enrichment_gen_ids"], [2])
        enrichment_mock.assert_called_once_with("PX-0020")

    def test_selected_proxy_with_multiple_gen_ids_is_ambiguous(self) -> None:
        source_row = _make_source_row("row-enrich-02", "BETA 3PK BLACK CREW SPORT SOCKS")
        proxy_items = [
            _make_proxy_item(20, "BETA 3PK BLACK CREW SPORT SOCKS", proxy_code="PX-0020"),
        ]
        ambiguous_attributes = ProxyPlanAttributes(
            gen_ids=[7, 19],
            ndl_ids=[14],
            prodcatg_ids=[1],
            enrichment_status="ambiguous_gen_id",
        )

        with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_cache()), patch(
            "pipeline.matcher.get_proxy_plan_attributes",
            return_value=ambiguous_attributes,
        ):
            match_result = match_rows([source_row], proxy_items)[0]

        self.assertTrue(match_result.enrichment_attempted)
        self.assertEqual(match_result.enrichment_status, "ambiguous_gen_id")
        self.assertIsNone(match_result.gen_id)
        self.assertEqual(match_result.gen_ids, [7, 19])
        self.assertEqual(match_result.ndl_ids, [14])
        self.assertEqual(match_result.prodcatg_ids, [1])
        self.assertEqual(match_result.debug_fields["enrichment_status"], "ambiguous_gen_id")

    def test_selected_proxy_with_no_downstream_rows_is_not_found(self) -> None:
        source_row = _make_source_row("row-enrich-03", "BETA 3PK BLACK CREW SPORT SOCKS")
        proxy_items = [
            _make_proxy_item(20, "BETA 3PK BLACK CREW SPORT SOCKS", proxy_code="PX-0020"),
        ]

        with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_cache()), patch(
            "pipeline.matcher.get_proxy_plan_attributes",
            return_value=ProxyPlanAttributes(enrichment_status="not_found"),
        ):
            match_result = match_rows([source_row], proxy_items)[0]

        self.assertTrue(match_result.enrichment_attempted)
        self.assertEqual(match_result.enrichment_status, "not_found")
        self.assertIsNone(match_result.gen_id)
        self.assertEqual(match_result.gen_ids, [])
        self.assertEqual(match_result.ndl_ids, [])
        self.assertEqual(match_result.prodcatg_ids, [])
        self.assertEqual(match_result.debug_fields["enrichment_status"], "not_found")

    def test_cache_direct_and_family_selection_paths_are_unchanged(self) -> None:
        resolved_attributes = ProxyPlanAttributes(
            gen_id=2,
            ndl_id=14,
            prodcatg_id=1,
            gen_ids=[2],
            ndl_ids=[14],
            prodcatg_ids=[1],
            enrichment_status="accepted",
        )

        with self.subTest("cache_match_path"):
            source_row = _make_source_row("row-cache-01", "3pk ladies cushion arch socks black")
            proxy_items = [
                _make_proxy_item(
                    1913,
                    "3PK LADIES MASSAGE CUSHION ARCH BLACK",
                    proxy_code="PX-001913",
                ),
                _make_proxy_item(
                    2000,
                    "3PK LADIES MASSAGE CUSHION ARCH WHITE",
                    proxy_code="PX-002000",
                ),
            ]
            cache = MappedDataCache(
                customer_id=1,
                customer_name="ACME",
                generated_from="unit_test",
                mapping_count=1,
                duplicates_exist=False,
                loaded_path="C:/tmp/mapped_data.json",
                lookup_by_description={
                    normalize_cache_description(source_row.raw_description): CachedMappingEntry(
                        pdf_description=source_row.raw_description,
                        hms_description="PRIMARK 3PK LADIES MASSAGE CUSHION ARCH BLACK",
                        proxy_code="PX-001913",
                    ),
                },
            )

            with patch("pipeline.matcher.load_mapping_cache", return_value=cache), patch(
                "pipeline.matcher.exact_match",
                side_effect=AssertionError("exact stage should not run for cache hits"),
            ), patch(
                "pipeline.matcher.cluster_filter",
                side_effect=AssertionError("direct stage should not run for cache hits"),
            ), patch(
                "pipeline.matcher.retrieve_candidates_for_source",
                side_effect=AssertionError("family stage should not run for cache hits"),
            ), patch(
                "pipeline.matcher.get_proxy_plan_attributes",
                return_value=resolved_attributes,
            ):
                match_result = match_rows([source_row], proxy_items)[0]

            self.assertEqual(match_result.decision_stage, "cache_match")
            self.assertEqual(match_result.reason, "cache_match")
            self.assertEqual(match_result.selected_proxy, 1913)

        with self.subTest("direct_match_path"):
            source_row = _make_source_row("row-direct-01", "5pk black crew socks")
            proxy_items = [
                _make_proxy_item(3001, "5PK BLACK CREW SPORT SOCKS", proxy_code="PX-003001"),
                _make_proxy_item(3002, "5PK BLACK CREW BASIC SOCKS", proxy_code="PX-003002"),
            ]
            direct_candidates = [
                _candidate(source_row.row_id, 3001, 0.97, 1),
                _candidate(source_row.row_id, 3002, 0.84, 2),
            ]

            with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_cache()), patch(
                "pipeline.matcher.exact_match",
                return_value=[],
            ), patch(
                "pipeline.matcher.cluster_filter",
                return_value=proxy_items,
            ), patch(
                "pipeline.matcher._score_proxies",
                return_value=direct_candidates,
            ), patch(
                "pipeline.matcher.retrieve_candidates_for_source",
                side_effect=AssertionError("family stage should not run for direct autoselect"),
            ), patch(
                "pipeline.matcher.get_proxy_plan_attributes",
                return_value=resolved_attributes,
            ):
                match_result = match_rows([source_row], proxy_items)[0]

            self.assertEqual(match_result.decision_stage, "direct_match")
            self.assertEqual(match_result.reason, "direct_match")
            self.assertEqual(match_result.selected_proxy, 3001)

        with self.subTest("family_match_path"):
            source_row = _make_source_row("row-family-01", "5pk black ankle socks")
            proxy_items = [
                _make_proxy_item(4001, "5PK BLACK ANKLE SPORT SOCKS", proxy_code="PX-004001"),
                _make_proxy_item(4002, "5PK BLACK ANKLE BASIC SOCKS", proxy_code="PX-004002"),
            ]
            direct_candidates = [
                _candidate(source_row.row_id, 4001, 0.71, 1),
                _candidate(source_row.row_id, 4002, 0.68, 2),
            ]
            family_candidates = [
                _candidate(source_row.row_id, 4001, 0.93, 1),
                _candidate(source_row.row_id, 4002, 0.77, 2),
            ]
            retrieval_result = SimpleNamespace(candidates=proxy_items)

            with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_cache()), patch(
                "pipeline.matcher.exact_match",
                return_value=[],
            ), patch(
                "pipeline.matcher.cluster_filter",
                return_value=proxy_items,
            ), patch(
                "pipeline.matcher._score_proxies",
                side_effect=[direct_candidates, family_candidates],
            ), patch(
                "pipeline.matcher.build_proxy_candidate_index",
                return_value=object(),
            ), patch(
                "pipeline.matcher.retrieve_candidates_for_source",
                return_value=retrieval_result,
            ), patch(
                "pipeline.matcher.get_proxy_plan_attributes",
                return_value=resolved_attributes,
            ):
                match_result = match_rows([source_row], proxy_items)[0]

            self.assertEqual(match_result.decision_stage, "family_match")
            self.assertEqual(match_result.reason, "family_match")
            self.assertEqual(match_result.selected_proxy, 4001)

    def test_enrichment_runs_only_after_proxy_selection(self) -> None:
        source_row = _make_source_row("row-enrich-04", "5pk mixed socks")
        proxy_items = [
            _make_proxy_item(5001, "5PK MIXED SOCKS", proxy_code="PX-005001"),
        ]
        retrieval_result = SimpleNamespace(candidates=[])

        with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_cache()), patch(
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
            return_value=retrieval_result,
        ), patch(
            "pipeline.matcher.get_proxy_plan_attributes",
            side_effect=AssertionError("enrichment should run only after final selection"),
        ):
            match_result = match_rows([source_row], proxy_items)[0]

        self.assertEqual(match_result.status, "review")
        self.assertIsNone(match_result.selected_proxy)
        self.assertFalse(match_result.enrichment_attempted)
        self.assertEqual(match_result.enrichment_status, "not_attempted")
        self.assertEqual(match_result.debug_fields["enrichment_status"], "not_attempted")
        self.assertEqual(match_result.debug_fields["enrichment_gen_ids"], [])


if __name__ == "__main__":
    unittest.main()
