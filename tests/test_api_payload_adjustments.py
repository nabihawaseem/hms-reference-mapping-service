from __future__ import annotations

import unittest

from api_service.mapper import map_process_response
from api_service.schemas import ProcessingMode
from api_service.service import _map_n8n_response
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
            period_amount_records=[
                SourcePeriodAmount(
                    period_id="Period 1",
                    period_label="Period 1",
                    wc_raw="07-Jan",
                    we_raw="03-Feb",
                    wc_date="2024-01-07",
                    we_date="2024-02-03",
                    pair_pack=5,
                    adj_amount=500.0,
                    amount=1200,
                ),
                SourcePeriodAmount(
                    period_id="Period 2",
                    period_label="Period 2",
                    wc_raw="04-Feb",
                    we_raw="02-Mar",
                    wc_date="2024-02-04",
                    we_date="2024-03-02",
                    pair_pack=5,
                    adj_amount=1000.0,
                    amount=2400,
                )
            ],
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
        self.assertEqual(len(approved.period_amount_records), 2)
        self.assertEqual(approved.period_amount_records[0].wc_date, "2024-01-07")
        self.assertEqual(approved.period_amount_records[0].we_date, "2024-02-03")
        self.assertEqual(approved.period_amount_records[0].pair_pack, 5)
        self.assertAlmostEqual(approved.period_amount_records[0].adj_amount or 0.0, 500.0)

    def test_needs_approval_row_falls_back_to_period_records_for_adjusted_values(self) -> None:
        source_row = ParsedSourceRow(
            row_id="row-0002",
            raw_description="3PK WHITE SPORT SOCKS",
            canonical_description="3PK WHITE SPORT SOCKS",
            pair_pack=3,
            period_amount_records=[
                SourcePeriodAmount(
                    period_id="P1",
                    wc_date="2024-03-03",
                    we_date="2024-03-30",
                    pair_pack=3,
                    adj_amount=30.0,
                    amount=120,
                ),
                SourcePeriodAmount(
                    period_id="P2",
                    wc_date="2024-03-31",
                    we_date="2024-04-27",
                    pair_pack=3,
                    adj_amount=7.5,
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
        self.assertEqual(len(needs.period_amount_records), 2)
        self.assertEqual(needs.period_amount_records[0].wc_date, "2024-03-03")
        self.assertEqual(needs.period_amount_records[0].we_date, "2024-03-30")
        self.assertEqual(needs.period_amount_records[0].pair_pack, 3)
        self.assertAlmostEqual(needs.period_amount_records[0].adj_amount or 0.0, 30.0)

    def test_n8n_response_includes_pair_pack_and_wc_we_dates(self) -> None:
        source_row = ParsedSourceRow(
            row_id="row-0003",
            raw_description="5PK BLACK CREW SOCKS",
            canonical_description="5PK BLACK CREW SOCKS",
            pair_pack=5,
            period_amount_records=[
                SourcePeriodAmount(
                    period_id="Period 1",
                    wc_date="2023-08-20",
                    we_date="2023-09-16",
                    pair_pack=5,
                    adj_amount=83.33333333333333,
                    amount=200,
                )
            ],
        )
        proxy_item = ProxyItem(
            proxy_id=11,
            proxy_code="PX-0011",
            description="5PK BLACK CREW SOCKS",
            canonical_description="5PK BLACK CREW SOCKS",
        )
        match_result = MatchResult(
            row_id="row-0003",
            status="matched",
            decision_stage="direct_match",
            match_type="direct_match",
            selected_proxy=11,
            confidence=0.99,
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
        n8n_response = _map_n8n_response(file_name="sample.pdf", response=response)

        self.assertEqual(len(n8n_response.matched_rows), 1)
        matched = n8n_response.matched_rows[0]
        self.assertEqual(matched.pair_pack, 5)
        self.assertEqual(matched.total_amount, 200.0)
        self.assertAlmostEqual(matched.total_adj_amount or 0.0, 83.33333333333333)
        self.assertEqual(len(matched.period_amount_records), 1)
        self.assertEqual(matched.period_amount_records[0].wc_date, "2023-08-20")
        self.assertEqual(matched.period_amount_records[0].we_date, "2023-09-16")
        self.assertEqual(matched.period_amount_records[0].pair_pack, 5)
        self.assertAlmostEqual(
            matched.period_amount_records[0].adj_amount or 0.0,
            83.33333333333333,
        )


if __name__ == "__main__":
    unittest.main()
