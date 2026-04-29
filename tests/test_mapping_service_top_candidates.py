from __future__ import annotations

import unittest
from unittest.mock import patch

import mapping_core.service as service
from models.proxy_models import ProxyItem
from pipeline.mapping_cache import MappedDataCache
from pipeline.parser import parse_description


def _build_proxy_item(proxy_id: int, proxy_code: str, description: str) -> ProxyItem:
    parsed = parse_description(description)
    return ProxyItem(
        proxy_id=proxy_id,
        proxy_code=proxy_code,
        description=str(parsed["normalized_description"]),
        canonical_description=str(parsed["canonical_description"]),
        pack_size=parsed["pack_size"],
        color=parsed["color"],
        segment=parsed["segment"],
        length_category=parsed["length_category"],
        features=list(parsed["features"]),
        normalized_description=str(parsed["normalized_description"]),
        tokens=list(parsed["tokens"]),
        identity_tokens=list(parsed["identity_tokens"]),
        variation_tokens=list(parsed["variation_tokens"]),
        noise_tokens=list(parsed["noise_tokens"]),
        family_signature=parsed["family_signature"],
        retrieval_keys=list(parsed["retrieval_keys"]),
    )


def _empty_mapping_cache() -> MappedDataCache:
    return MappedDataCache(
        customer_id=186,
        customer_name="PRIMARK",
        generated_from="test",
        mapping_count=0,
        duplicates_exist=False,
        loaded_path="test-cache",
        lookup_by_description={},
    )


class MappingServiceTopCandidatesTests(unittest.TestCase):
    def test_review_response_includes_top_candidates_when_catalog_is_populated(self) -> None:
        proxies = [
            _build_proxy_item(1, "PX-WHITE", "BS 5PK SPORT TERRY ANKLE WHITE"),
            _build_proxy_item(2, "PX-STRIPE", "BS 5PK SPORT TERRY AS STRIPE"),
            _build_proxy_item(3, "PX-BLUE", "BS 5PK SPORT TERRY TRAINER LINER BLUE"),
        ]
        loader_state = {
            "status": "loaded",
            "load_succeeded": True,
            "source": "test://proxy-catalog",
            "catalog_size": len(proxies),
            "master_row_count": len(proxies),
            "detail_row_count": 0,
            "used_process_cache": False,
            "force_refresh": False,
            "last_error": None,
            "last_loaded_at": "2026-04-29T00:00:00+00:00",
        }

        with patch("pipeline.matcher.load_mapping_cache", return_value=_empty_mapping_cache()):
            with patch("mapping_core.service.get_proxy_catalog_load_info", return_value=loader_state):
                with patch.multiple(
                    service,
                    _PROXY_CATALOG=proxies,
                    _PROXY_LOOKUP_BY_ID={item.proxy_id: item for item in proxies},
                    _PROXY_CATALOG_INITIALIZED=True,
                    _PROXY_CATALOG_INIT_COUNT=1,
                    _PROXY_CATALOG_INIT_ATTEMPT_COUNT=1,
                ):
                    result = service.map_single_description(
                        "BS 5PK SPORT TERRY ANKLE BLACK"
                    )

        self.assertEqual(result["status"], "review")
        self.assertGreater(len(result["top_candidates"]), 0)
        self.assertLessEqual(len(result["top_candidates"]), 3)
        self.assertEqual(
            {candidate["proxy_code"] for candidate in result["top_candidates"]},
            {"PX-WHITE", "PX-STRIPE"},
        )
        self.assertEqual(
            {candidate["proxy_id"] for candidate in result["top_candidates"]},
            {1, 2},
        )
        expected_descriptions = {
            proxy.proxy_code: proxy.description
            for proxy in proxies
            if proxy.proxy_code in {"PX-WHITE", "PX-STRIPE"}
        }
        self.assertEqual(
            {
                candidate["proxy_code"]: candidate["proxy_description"]
                for candidate in result["top_candidates"]
            },
            expected_descriptions,
        )
        self.assertEqual(result["diagnostics"]["proxy_cache"]["catalog_size"], 3)
        self.assertEqual(
            result["diagnostics"]["matching"]["debug_fields"]["review_reason"],
            "tied_top_score",
        )

    def test_failed_catalog_load_does_not_mark_cache_initialized(self) -> None:
        failed_loader_state = {
            "status": "connection_unavailable",
            "load_succeeded": False,
            "source": "oracle://proxy-catalog",
            "catalog_size": 0,
            "master_row_count": 0,
            "detail_row_count": 0,
            "used_process_cache": False,
            "force_refresh": True,
            "last_error": "Oracle driver 'oracledb' is not installed.",
            "last_loaded_at": "2026-04-29T00:00:00+00:00",
        }
        successful_proxy = _build_proxy_item(
            1,
            "PX-WHITE",
            "BS 5PK SPORT TERRY ANKLE WHITE",
        )
        successful_loader_state = {
            **failed_loader_state,
            "status": "loaded",
            "load_succeeded": True,
            "catalog_size": 1,
            "master_row_count": 1,
            "last_error": None,
        }

        with patch.multiple(
            service,
            _PROXY_CATALOG=[],
            _PROXY_LOOKUP_BY_ID={},
            _PROXY_CATALOG_INITIALIZED=False,
            _PROXY_CATALOG_INIT_COUNT=0,
            _PROXY_CATALOG_INIT_ATTEMPT_COUNT=0,
        ):
            with patch("mapping_core.service.load_proxy_items", return_value=[]):
                with patch(
                    "mapping_core.service.get_proxy_catalog_load_info",
                    return_value=failed_loader_state,
                ):
                    service.initialize_proxy_catalog(force_refresh=True)

            failed_state = service.get_proxy_catalog_state()
            self.assertFalse(failed_state["initialized"])
            self.assertEqual(failed_state["catalog_size"], 0)
            self.assertEqual(failed_state["init_count"], 0)
            self.assertEqual(failed_state["init_attempt_count"], 1)

            with patch(
                "mapping_core.service.load_proxy_items",
                return_value=[successful_proxy],
            ):
                with patch(
                    "mapping_core.service.get_proxy_catalog_load_info",
                    return_value=successful_loader_state,
                ):
                    service.initialize_proxy_catalog(force_refresh=True)

            successful_state = service.get_proxy_catalog_state()
            self.assertTrue(successful_state["initialized"])
            self.assertEqual(successful_state["catalog_size"], 1)
            self.assertEqual(successful_state["init_count"], 1)
            self.assertEqual(successful_state["init_attempt_count"], 2)


if __name__ == "__main__":
    unittest.main()
