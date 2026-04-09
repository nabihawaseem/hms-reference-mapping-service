from __future__ import annotations

import unittest

import pandas as pd

from models.source_models import ParsedSourceDocument, PeriodColumnMetadata
from pipeline.ingest import _build_period_amount_records, add_pair_pack_adjustments
from pipeline.parser import parse_source_records


class IngestPairPackAdjustmentTests(unittest.TestCase):
    def test_extracts_pair_pack_and_computes_adjusted_months(self) -> None:
        frame = pd.DataFrame(
            [
                {
                    "Description": "5PK TERRY TRAINER LINER BLACK",
                    "January": 20000,
                    "March": 37500,
                    "April": 22500,
                }
            ]
        )

        result = add_pair_pack_adjustments(frame)

        self.assertEqual(result.iloc[0]["pair_pack"], 5)
        self.assertEqual(result.iloc[0]["January"], 20000)
        self.assertAlmostEqual(result.iloc[0]["January_adj"], 8333.333333333334)
        self.assertAlmostEqual(result.iloc[0]["March_adj"], 15625.0)
        self.assertAlmostEqual(result.iloc[0]["April_adj"], 9375.0)

    def test_defaults_pair_pack_and_treats_invalid_month_values_as_zero(self) -> None:
        frame = pd.DataFrame(
            [
                {
                    "Description": "NO VALID PACK TOKEN",
                    "January": "not-a-number",
                    "February": None,
                    "March": "",
                },
                {
                    "Description": "7PK TRAINER WHITE",
                    "January": 1200,
                    "February": "300",
                    "March": None,
                },
            ]
        )

        result = add_pair_pack_adjustments(frame)

        self.assertEqual(result.iloc[0]["pair_pack"], 1)
        self.assertEqual(result.iloc[0]["January_adj"], 0.0)
        self.assertEqual(result.iloc[0]["February_adj"], 0.0)
        self.assertEqual(result.iloc[0]["March_adj"], 0.0)

        self.assertEqual(result.iloc[1]["pair_pack"], 7)
        self.assertAlmostEqual(result.iloc[1]["January_adj"], 700.0)
        self.assertAlmostEqual(result.iloc[1]["February_adj"], 175.0)
        self.assertEqual(result.iloc[1]["March_adj"], 0.0)

    def test_uses_raw_description_when_description_column_missing(self) -> None:
        frame = pd.DataFrame(
            [
                {
                    "raw_description": "BS 5PK SPORT TERRY AS",
                    "January": 120,
                }
            ]
        )

        result = add_pair_pack_adjustments(frame)

        self.assertEqual(result.iloc[0]["pair_pack"], 5)
        self.assertAlmostEqual(result.iloc[0]["January_adj"], 50.0)

    def test_handles_empty_rows_without_crashing(self) -> None:
        frame = pd.DataFrame(columns=["Description", "January"])

        result = add_pair_pack_adjustments(frame)

        self.assertIn("pair_pack", result.columns)
        self.assertIn("January_adj", result.columns)
        self.assertIn("December_adj", result.columns)
        self.assertEqual(len(result), 0)

    def test_parse_source_records_preserves_pair_pack_and_adjusted_values(self) -> None:
        frame = pd.DataFrame(
            [
                {
                    "row_id": "row-1001",
                    "dept_id": "D10",
                    "raw_description": "5PK CREW BLACK",
                    "January": 1200,
                    "February": "600",
                }
            ]
        )
        transformed = add_pair_pack_adjustments(frame)

        rows = parse_source_records(transformed)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].pair_pack, 5)
        self.assertEqual(rows[0].monthly_values["January"], 1200.0)
        self.assertAlmostEqual(rows[0].monthly_adjusted_values["January_adj"], 500.0)
        self.assertAlmostEqual(rows[0].monthly_adjusted_values["February_adj"], 250.0)

    def test_derives_month_values_from_period_amount_records_when_month_columns_missing(self) -> None:
        frame = pd.DataFrame(
            [
                {
                    "row_id": "row-2001",
                    "dept_id": "D10",
                    "raw_description": "5PK CREW BLACK",
                    "period_amount_records": [
                        {
                            "period_id": "Period 1",
                            "period_label": "Period 1",
                            "month_name": "March",
                            "wc_date": "2024-03-03",
                            "we_date": "2024-03-30",
                            "amount": 1200,
                        },
                        {
                            "period_id": "Period 2",
                            "period_label": "Period 2",
                            "month_name": "March",
                            "wc_date": "2024-03-31",
                            "we_date": "2024-04-27",
                            "amount": 300,
                        },
                        {
                            "period_id": "Period 3",
                            "period_label": "Period 3",
                            "month_name": "April",
                            "wc_date": "2024-04-28",
                            "we_date": "2024-05-25",
                            "amount": 600,
                        },
                    ],
                }
            ]
        )

        result = add_pair_pack_adjustments(frame)

        self.assertEqual(result.iloc[0]["March"], 1500.0)
        self.assertEqual(result.iloc[0]["April"], 600.0)
        self.assertAlmostEqual(result.iloc[0]["March_adj"], 625.0)
        self.assertAlmostEqual(result.iloc[0]["April_adj"], 250.0)

    def test_period_amount_records_expose_wc_and_we_dates(self) -> None:
        source_document = ParsedSourceDocument(
            period_columns=[
                PeriodColumnMetadata(
                    name="Period 1",
                    period_label="Period 1",
                    x_center=100.0,
                    x_left=90.0,
                    x_right=110.0,
                    wc_raw="20-Aug",
                    we_raw="16-Sep",
                    wc_date="2023-08-20",
                    we_date="2023-09-16",
                    month_name="August",
                    month_number=8,
                ),
                PeriodColumnMetadata(
                    name="Period 2",
                    period_label="Period 2",
                    x_center=120.0,
                    x_left=110.0,
                    x_right=130.0,
                    wc_raw="17-Sep",
                    we_raw="14-Oct",
                    wc_date="2023-09-17",
                    we_date="2023-10-14",
                    month_name="September",
                    month_number=9,
                ),
            ]
        )

        records = _build_period_amount_records(
            {"Period 2": 300, "Period 1": 200},
            source_document,
        )

        self.assertEqual(records[0]["period_id"], "Period 1")
        self.assertEqual(records[0]["period_label"], "Period 1")
        self.assertEqual(records[0]["wc_raw"], "20-Aug")
        self.assertEqual(records[0]["we_raw"], "16-Sep")
        self.assertEqual(records[0]["wc_date"], "2023-08-20")
        self.assertEqual(records[0]["we_date"], "2023-09-16")
        self.assertEqual(records[1]["period_id"], "Period 2")
        self.assertEqual(records[1]["wc_date"], "2023-09-17")
        self.assertEqual(records[1]["we_date"], "2023-10-14")

    def test_parse_source_records_keeps_wc_and_we_dates(self) -> None:
        frame = pd.DataFrame(
            [
                {
                    "row_id": "row-3001",
                    "dept_id": "D15",
                    "raw_description": "5PK BLACK CREW",
                    "period_amount_records": [
                        {
                            "period_id": "Period 1",
                            "period_label": "Period 1",
                            "wc_raw": "20-Aug",
                            "we_raw": "16-Sep",
                            "wc_date": "2023-08-20",
                            "we_date": "2023-09-16",
                            "month_name": "August",
                            "amount": 1200,
                        }
                    ],
                }
            ]
        )

        transformed = add_pair_pack_adjustments(frame)
        rows = parse_source_records(transformed)

        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0].period_amount_records), 1)
        period_record = rows[0].period_amount_records[0]
        self.assertEqual(period_record.wc_date, "2023-08-20")
        self.assertEqual(period_record.we_date, "2023-09-16")


if __name__ == "__main__":
    unittest.main()
