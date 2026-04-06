from __future__ import annotations

import unittest

import pandas as pd

from pipeline.ingest import add_pair_pack_adjustments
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
                        {"period_id": "Period 1", "month_name": "March", "amount": 1200},
                        {"period_id": "Period 2", "month_name": "March", "amount": 300},
                        {"period_id": "Period 3", "month_name": "April", "amount": 600},
                    ],
                }
            ]
        )

        result = add_pair_pack_adjustments(frame)

        self.assertEqual(result.iloc[0]["March"], 1500.0)
        self.assertEqual(result.iloc[0]["April"], 600.0)
        self.assertAlmostEqual(result.iloc[0]["March_adj"], 625.0)
        self.assertAlmostEqual(result.iloc[0]["April_adj"], 250.0)


if __name__ == "__main__":
    unittest.main()
