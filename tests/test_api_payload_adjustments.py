from __future__ import annotations

import unittest

from api_service.mapper import map_process_response
from api_service.schemas import ProcessingMode
from models.match_models import MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow, SourcePeriodAmount
from run_pipeline import PipelineRunResult


class ApiPayloadAdjustmentTests(unittest.TestCase):
    def test_approved_row_includes_pair_pack_adjusted_months_and_adj_total(self) -> None:
        source_row = ParsedSourceRow(
            row_id="row-0001",
            raw_description="5PK BLACK CREW SOCKS",
            canonical_description="5PK BLACK CREW SOCKS",
            pair_pack=5,
            monthly_values={
                "January": 1200.0,
                "February": 2400.0,
            },
            monthly_adjusted_values={
                "January_adj": 500.0,
                "February_adj": 1000.0,
            },
            row_total=3600,
        )
        proxy_item = ProxyItem(
            proxy_id=10,
            proxy_code="PX-0010",
            description="5PK BLACK CREW SOCKS",
            canonical_description="5PK BLACK CREW SOCKS",
        )
        match_result = MatchResult(
            row_id="row-0001",
            status="matched",
            decision_stage="direct_match",
            match_type="direct_match",
            selected_proxy=10,
            confidence=0.97,
            reason="direct_match",
        )
        run_result = PipelineRunResult(
            source_rows=[source_row],
            proxy_items=[proxy_item],
            match_results=[match_result],
        )

        response = map_process_response(
            result=run_result,
            file_path="C:/tmp/sample.pdf",
            mode=ProcessingMode.full,
        )

        self.assertEqual(len(response.approved_rows), 1)
        approved = response.approved_rows[0]
        self.assertEqual(approved.pair_pack, 5)
        self.assertEqual(approved.january, 1200.0)
        self.assertEqual(approved.february, 2400.0)
        self.assertEqual(approved.january_adj, 500.0)
        self.assertEqual(approved.february_adj, 1000.0)
        self.assertEqual(approved.total, 3600.0)
        self.assertEqual(approved.adj_total, 1500.0)

    def test_needs_approval_row_falls_back_to_period_records_for_adjusted_values(self) -> None:
        source_row = ParsedSourceRow(
            row_id="row-0002",
            raw_description="3PK WHITE SPORT SOCKS",
            canonical_description="3PK WHITE SPORT SOCKS",
            pair_pack=3,
            period_amount_records=[
                SourcePeriodAmount(
                    period_id="P1",
                    month_name="March",
                    amount=120,
                ),
                SourcePeriodAmount(
                    period_id="P2",
                    month_name="March",
                    amount=30,
                ),
            ],
        )
        match_result = MatchResult(
            row_id="row-0002",
            status="review",
            decision_stage="review_after_family",
            match_type="review_after_family",
            selected_proxy=None,
            confidence=0.35,
            reason="review_after_family",
        )
        run_result = PipelineRunResult(
            source_rows=[source_row],
            proxy_items=[],
            match_results=[match_result],
        )

        response = map_process_response(
            result=run_result,
            file_path="C:/tmp/sample.pdf",
            mode=ProcessingMode.full,
        )

        self.assertEqual(len(response.needs_approval_rows), 1)
        needs = response.needs_approval_rows[0]
        self.assertEqual(needs.pair_pack, 3)
        self.assertEqual(needs.march, 150.0)
        self.assertAlmostEqual(needs.march_adj, 37.5)
        self.assertEqual(needs.total, 150.0)
        self.assertAlmostEqual(needs.adj_total, 37.5)


if __name__ == "__main__":
    unittest.main()
