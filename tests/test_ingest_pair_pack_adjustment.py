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
                            "wc_date": "2024-03-03",
                            "we_date": "2024-03-30",
                            "amount": 1200,
                        },
                        {
                            "period_id": "Period 2",
                            "period_label": "Period 2",
                            "wc_date": "2024-03-31",
                            "we_date": "2024-04-27",
                            "amount": 300,
                        },
                        {
                            "period_id": "Period 3",
                            "period_label": "Period 3",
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
        period_records = result.iloc[0]["period_amount_records"]
        self.assertEqual(period_records[0]["pair_pack"], 5)
        self.assertAlmostEqual(period_records[0]["adj_amount"], 500.0)
        self.assertEqual(period_records[1]["pair_pack"], 5)
        self.assertAlmostEqual(period_records[1]["adj_amount"], 125.0)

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
        self.assertIsNone(records[0]["pair_pack"])
        self.assertIsNone(records[0]["adj_amount"])
        self.assertEqual(records[1]["period_id"], "Period 2")
        self.assertEqual(records[1]["wc_date"], "2023-09-17")
        self.assertEqual(records[1]["we_date"], "2023-10-14")

    def test_period_alignment_uses_header_position_when_period_13_is_first(self) -> None:
        source_document = ParsedSourceDocument(
            period_columns=[
                PeriodColumnMetadata(
                    name="Period 13",
                    period_label="Period 13",
                    x_center=100.0,
                    x_left=90.0,
                    x_right=110.0,
                    wc_raw="20-Aug",
                    we_raw="16-Sep",
                    wc_date="2023-08-20",
                    we_date="2023-09-16",
                ),
                PeriodColumnMetadata(
                    name="Period 1",
                    period_label="Period 1",
                    x_center=120.0,
                    x_left=110.0,
                    x_right=130.0,
                    wc_raw="17-Sep",
                    we_raw="14-Oct",
                    wc_date="2023-09-17",
                    we_date="2023-10-14",
                ),
                PeriodColumnMetadata(
                    name="Period 2",
                    period_label="Period 2",
                    x_center=140.0,
                    x_left=130.0,
                    x_right=150.0,
                    wc_raw="15-Oct",
                    we_raw="11-Nov",
                    wc_date="2023-10-15",
                    we_date="2023-11-11",
                ),
                PeriodColumnMetadata(
                    name="Period 3",
                    period_label="Period 3",
                    x_center=160.0,
                    x_left=150.0,
                    x_right=170.0,
                    wc_raw="12-Nov",
                    we_raw="09-Dec",
                    wc_date="2023-11-12",
                    we_date="2023-12-09",
                ),
            ]
        )

        # Deliberately misleading key labels; ordered amounts are the source of truth.
        period_amounts = {
            "Period 1": 15666,
            "Period 2": 7167,
            "Period 3": 7250,
        }
        ordered_period_amounts = [15666, 7167, 7250, None]
        records = _build_period_amount_records(
            period_amounts,
            source_document,
            ordered_period_amounts=ordered_period_amounts,
        )

        self.assertEqual(
            [(record["period_id"], record["amount"]) for record in records],
            [("Period 13", 15666), ("Period 1", 7167), ("Period 2", 7250)],
        )
        self.assertEqual(records[0]["wc_date"], "2023-08-20")
        self.assertEqual(records[0]["we_date"], "2023-09-16")

    def test_ss24_style_first_amount_maps_to_period_13(self) -> None:
        source_document = ParsedSourceDocument(
            period_columns=[
                PeriodColumnMetadata(
                    name="Period 13",
                    period_label="Period 13",
                    x_center=100.0,
                    x_left=90.0,
                    x_right=110.0,
                    wc_raw="20-Aug",
                    we_raw="16-Sep",
                    wc_date="2023-08-20",
                    we_date="2023-09-16",
                ),
                PeriodColumnMetadata(
                    name="Period 1",
                    period_label="Period 1",
                    x_center=120.0,
                    x_left=110.0,
                    x_right=130.0,
                    wc_raw="17-Sep",
                    we_raw="14-Oct",
                    wc_date="2023-09-17",
                    we_date="2023-10-14",
                ),
                PeriodColumnMetadata(
                    name="Period 2",
                    period_label="Period 2",
                    x_center=140.0,
                    x_left=130.0,
                    x_right=150.0,
                    wc_raw="15-Oct",
                    we_raw="11-Nov",
                    wc_date="2023-10-15",
                    we_date="2023-11-11",
                ),
            ]
        )
        records = _build_period_amount_records(
            {"Period 1": 1},
            source_document,
            ordered_period_amounts=[15666, 7167, 7250],
        )
        self.assertEqual(records[0]["period_id"], "Period 13")
        self.assertEqual(records[0]["amount"], 15666)

    def test_ss25_style_first_amount_maps_to_period_13(self) -> None:
        source_document = ParsedSourceDocument(
            period_columns=[
                PeriodColumnMetadata(
                    name="Period 13",
                    period_label="Period 13",
                    x_center=100.0,
                    x_left=90.0,
                    x_right=110.0,
                    wc_raw="18-Aug",
                    we_raw="14-Sep",
                    wc_date="2024-08-18",
                    we_date="2024-09-14",
                ),
                PeriodColumnMetadata(
                    name="Period 1",
                    period_label="Period 1",
                    x_center=120.0,
                    x_left=110.0,
                    x_right=130.0,
                    wc_raw="15-Sep",
                    we_raw="12-Oct",
                    wc_date="2024-09-15",
                    we_date="2024-10-12",
                ),
                PeriodColumnMetadata(
                    name="Period 2",
                    period_label="Period 2",
                    x_center=140.0,
                    x_left=130.0,
                    x_right=150.0,
                    wc_raw="13-Oct",
                    we_raw="09-Nov",
                    wc_date="2024-10-13",
                    we_date="2024-11-09",
                ),
            ]
        )
        records = _build_period_amount_records(
            {"Period 1": 1},
            source_document,
            ordered_period_amounts=[22000, 17000, 9000],
        )
        self.assertEqual(records[0]["period_id"], "Period 13")
        self.assertEqual(records[0]["amount"], 22000)

    def test_header_starting_with_period_1_keeps_existing_alignment(self) -> None:
        source_document = ParsedSourceDocument(
            period_columns=[
                PeriodColumnMetadata(
                    name="Period 1",
                    period_label="Period 1",
                    x_center=100.0,
                    x_left=90.0,
                    x_right=110.0,
                    wc_date="2024-01-07",
                    we_date="2024-02-03",
                ),
                PeriodColumnMetadata(
                    name="Period 2",
                    period_label="Period 2",
                    x_center=120.0,
                    x_left=110.0,
                    x_right=130.0,
                    wc_date="2024-02-04",
                    we_date="2024-03-02",
                ),
                PeriodColumnMetadata(
                    name="Period 3",
                    period_label="Period 3",
                    x_center=140.0,
                    x_left=130.0,
                    x_right=150.0,
                    wc_date="2024-03-03",
                    we_date="2024-03-30",
                ),
            ]
        )
        records = _build_period_amount_records(
            {"Period 1": 100, "Period 2": 200, "Period 3": 300},
            source_document,
            ordered_period_amounts=[100, 200, 300],
        )
        self.assertEqual(
            [(record["period_id"], record["amount"]) for record in records],
            [("Period 1", 100), ("Period 2", 200), ("Period 3", 300)],
        )

    def test_period_alignment_preserves_wc_we_amount_and_adj_amount(self) -> None:
        source_document = ParsedSourceDocument(
            period_columns=[
                PeriodColumnMetadata(
                    name="Period 13",
                    period_label="Period 13",
                    x_center=100.0,
                    x_left=90.0,
                    x_right=110.0,
                    wc_raw="20-Aug",
                    we_raw="16-Sep",
                    wc_date="2023-08-20",
                    we_date="2023-09-16",
                ),
                PeriodColumnMetadata(
                    name="Period 1",
                    period_label="Period 1",
                    x_center=120.0,
                    x_left=110.0,
                    x_right=130.0,
                    wc_raw="17-Sep",
                    we_raw="14-Oct",
                    wc_date="2023-09-17",
                    we_date="2023-10-14",
                ),
            ]
        )
        initial_records = _build_period_amount_records(
            {"Period 1": 10},
            source_document,
            ordered_period_amounts=[15666, 7167],
        )
        frame = pd.DataFrame(
            [
                {
                    "row_id": "row-901",
                    "raw_description": "5PK TEST",
                    "period_amount_records": initial_records,
                }
            ]
        )

        adjusted = add_pair_pack_adjustments(frame)
        records = adjusted.iloc[0]["period_amount_records"]
        self.assertEqual(records[0]["period_id"], "Period 13")
        self.assertEqual(records[0]["wc_date"], "2023-08-20")
        self.assertEqual(records[0]["we_date"], "2023-09-16")
        self.assertEqual(records[0]["amount"], 15666)
        self.assertEqual(records[0]["pair_pack"], 5)
        self.assertAlmostEqual(records[0]["adj_amount"], 6527.5)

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
                            "pair_pack": 5,
                            "adj_amount": 500.0,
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
        self.assertEqual(period_record.pair_pack, 5)
        self.assertAlmostEqual(period_record.adj_amount or 0.0, 500.0)


if __name__ == "__main__":
    unittest.main()
