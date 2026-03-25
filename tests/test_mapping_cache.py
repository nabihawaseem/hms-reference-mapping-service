from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.mapping_cache import (
    CachedMappingEntry,
    MappedDataCache,
    MappingCacheValidationError,
    clear_mapping_cache,
    load_mapping_cache,
    normalize_cache_description,
)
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


def _make_proxy_item(proxy_id: int, description: str, proxy_code: str | None = None) -> ProxyItem:
    parsed = parse_description(description)
    return ProxyItem(
        proxy_id=proxy_id,
        proxy_code=proxy_code or f"PX-{proxy_id:04d}",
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


class MappingCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_mapping_cache()

    def tearDown(self) -> None:
        clear_mapping_cache()

    def test_load_mapping_cache_builds_normalized_lookup(self) -> None:
        payload = {
            "customer_id": 1,
            "customer_name": "ACME",
            "generated_from": "unit_test",
            "mappings": [
                {
                    "pdf_description": "  Men's   Crew  Sock  ",
                    "hms_description": "Men crew",
                    "proxy_code": " PX-0001 ",
                }
            ],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "mapped_data.json"
            cache_path.write_text(json.dumps(payload), encoding="utf-8")
            cache = load_mapping_cache(cache_path)

        self.assertEqual(cache.mapping_count, 1)
        self.assertFalse(cache.duplicates_exist)
        self.assertEqual(cache.loaded_path, str(cache_path.resolve()))
        self.assertEqual(
            cache.lookup_by_description[normalize_cache_description("men's crew sock")].proxy_code,
            "PX-0001",
        )

    def test_load_mapping_cache_rejects_duplicate_normalized_descriptions(self) -> None:
        payload = {
            "customer_id": 1,
            "customer_name": "ACME",
            "generated_from": "unit_test",
            "mappings": [
                {
                    "pdf_description": "Men's Crew Sock",
                    "hms_description": "x",
                    "proxy_code": "PX-0001",
                },
                {
                    "pdf_description": " MEN\u2019S  CREW   SOCK ",
                    "hms_description": "y",
                    "proxy_code": "PX-0002",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "mapped_data.json"
            cache_path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(MappingCacheValidationError) as exc:
                load_mapping_cache(cache_path)

        self.assertIn("duplicate pdf_description", str(exc.exception))

    def test_match_rows_uses_cache_hit_before_existing_match_stages(self) -> None:
        source_row = _make_source_row("row-cache-01", "3pk ladies cushion arch socks black")
        proxy_items = [
            _make_proxy_item(1913, "3PK LADIES MASSAGE CUSHION ARCH BLACK", proxy_code="PX-001913"),
            _make_proxy_item(2000, "3PK LADIES MASSAGE CUSHION ARCH WHITE", proxy_code="PX-002000"),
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
            return_value=ProxyPlanAttributes(enrichment_status="not_found"),
        ):
            match_result = match_rows([source_row], proxy_items)[0]

        self.assertEqual(match_result.status, "matched")
        self.assertEqual(match_result.decision_stage, "cache_match")
        self.assertEqual(match_result.match_type, "cache_match")
        self.assertEqual(match_result.reason, "cache_match")
        self.assertEqual(match_result.selected_proxy, 1913)
        self.assertEqual(match_result.confidence, 1.0)
        self.assertEqual(len(match_result.top_candidates), 1)
        self.assertEqual(match_result.top_candidates[0].proxy_id, 1913)
        self.assertTrue(match_result.debug_fields["cache_lookup_attempted"])
        self.assertTrue(match_result.debug_fields["cache_hit"])
        self.assertEqual(
            match_result.debug_fields["cache_lookup_key"],
            normalize_cache_description(source_row.raw_description),
        )
        self.assertEqual(match_result.debug_fields["cache_loaded_path"], "C:/tmp/mapped_data.json")
        self.assertEqual(match_result.debug_fields["cache_source"], "mapped_data.json")
        self.assertIn("matched_pdf_description", match_result.debug_fields)
        self.assertIn("matched_hms_description", match_result.debug_fields)
        self.assertEqual(match_result.debug_fields["proxy_code"], "PX-001913")

    def test_match_rows_falls_back_to_existing_logic_when_cache_misses(self) -> None:
        source_row = _make_source_row("row-cache-02", "BETA 3PK BLACK CREW SPORT SOCKS")
        proxy_items = [
            _make_proxy_item(20, "BETA 3PK BLACK CREW SPORT SOCKS", proxy_code="PX-0020"),
            _make_proxy_item(21, "BETA 3PK BLACK CREW BASIC SOCKS", proxy_code="PX-0021"),
        ]
        cache = MappedDataCache(
            customer_id=1,
            customer_name="ACME",
            generated_from="unit_test",
            mapping_count=0,
            duplicates_exist=False,
            loaded_path="C:/tmp/mapped_data.json",
            lookup_by_description={},
        )

        with patch("pipeline.matcher.load_mapping_cache", return_value=cache), patch(
            "pipeline.matcher.get_proxy_plan_attributes",
            return_value=ProxyPlanAttributes(enrichment_status="not_found"),
        ):
            match_result = match_rows([source_row], proxy_items)[0]

        self.assertEqual(match_result.status, "matched")
        self.assertEqual(match_result.decision_stage, "exact_match")
        self.assertEqual(match_result.reason, "exact_match")
        self.assertEqual(match_result.selected_proxy, 20)
        self.assertTrue(match_result.debug_fields["cache_lookup_attempted"])
        self.assertFalse(match_result.debug_fields["cache_hit"])
        self.assertEqual(
            match_result.debug_fields["cache_lookup_key"],
            normalize_cache_description(source_row.raw_description),
        )
        self.assertEqual(match_result.debug_fields["cache_loaded_path"], "C:/tmp/mapped_data.json")

    def test_match_rows_fails_when_cached_proxy_code_is_missing_from_db_records(self) -> None:
        source_row = _make_source_row("row-cache-03", "3pk thermal socks")
        proxy_items = [
            _make_proxy_item(3578, "3PK THERMAL SOCKS BLACK", proxy_code="PX-003578"),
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
                    hms_description="3PK THERMAL SOCKS BLACK",
                    proxy_code="PX-003579",
                ),
            },
        )

        with patch("pipeline.matcher.load_mapping_cache", return_value=cache), patch(
            "pipeline.matcher.find_proxy_item_by_code",
            return_value=None,
        ):
            with self.assertRaises(ValueError) as exc:
                match_rows([source_row], proxy_items)

        self.assertIn("PX-003579", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
