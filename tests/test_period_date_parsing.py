from __future__ import annotations

import unittest

from pipeline.parsing.date_utils import (
    resolve_anchor_year_from_document_text,
    resolve_period_date_sequence,
)
from pipeline.parsing.header import _parse_wc_we_tokens


class PeriodDateParsingTests(unittest.TestCase):
    def test_same_year_periods_resolve_with_anchor_year(self) -> None:
        resolved = resolve_period_date_sequence(
            [
                ("Period 1", "03-Mar", "30-Mar"),
                ("Period 2", "31-Mar", "27-Apr"),
                ("Period 3", "28-Apr", "25-May"),
            ],
            anchor_year=2024,
        )

        self.assertEqual(resolved[0].wc_date, "2024-03-03")
        self.assertEqual(resolved[0].we_date, "2024-03-30")
        self.assertEqual(resolved[1].wc_date, "2024-03-31")
        self.assertEqual(resolved[1].we_date, "2024-04-27")
        self.assertEqual(resolved[2].wc_date, "2024-04-28")
        self.assertEqual(resolved[2].we_date, "2024-05-25")

    def test_year_rollover_from_anchor_year(self) -> None:
        resolved = resolve_period_date_sequence(
            [
                ("Period 4", "10-Dec", "06-Jan"),
                ("Period 5", "07-Jan", "03-Feb"),
                ("Period 6", "04-Feb", "02-Mar"),
            ],
            anchor_year=2023,
        )

        self.assertEqual(resolved[0].wc_date, "2023-12-10")
        self.assertEqual(resolved[0].we_date, "2024-01-06")
        self.assertEqual(resolved[1].wc_date, "2024-01-07")
        self.assertEqual(resolved[1].we_date, "2024-02-03")
        self.assertEqual(resolved[2].wc_date, "2024-02-04")
        self.assertEqual(resolved[2].we_date, "2024-03-02")

    def test_split_wc_we_tokens_are_parsed(self) -> None:
        wc_raw, we_raw = _parse_wc_we_tokens(["WC", "20", "Aug", "to", "WE", "16", "Sep"])

        self.assertEqual(wc_raw, "20-Aug")
        self.assertEqual(we_raw, "16-Sep")

    def test_missing_relevant_buyer_date_uses_deterministic_fallback(self) -> None:
        resolution = resolve_anchor_year_from_document_text(
            "Supplier overview issued on 14/12/2023 for planning."
        )

        self.assertEqual(resolution.anchor_year, 2023)
        self.assertIsNone(resolution.relevant_buyer_date)
        self.assertEqual(resolution.source, "first_document_date")
        self.assertIn("relevant_buyer_date_missing_or_unparseable", resolution.validation_flags)
        self.assertIn(
            "period_anchor_year_fallback_document_date:2023-12-14",
            resolution.validation_flags,
        )

    def test_relevant_buyer_date_is_preferred_when_available(self) -> None:
        resolution = resolve_anchor_year_from_document_text(
            "Please submit to the RELEVANT BUYER by 25/08/2023."
        )

        self.assertEqual(resolution.anchor_year, 2023)
        self.assertEqual(resolution.relevant_buyer_date, "2023-08-25")
        self.assertEqual(resolution.source, "relevant_buyer_date")
        self.assertEqual(resolution.validation_flags, [])

    def test_missing_buyer_and_document_dates_fall_back_to_default_anchor(self) -> None:
        resolution = resolve_anchor_year_from_document_text("No explicit calendar dates in this text.")

        self.assertEqual(resolution.anchor_year, 1900)
        self.assertEqual(resolution.source, "default_anchor_year")
        self.assertIn(
            "period_anchor_year_fallback_default:1900",
            resolution.validation_flags,
        )

    def test_malformed_tokens_raise_validation_flags(self) -> None:
        resolved = resolve_period_date_sequence(
            [
                ("Period 1", "31-Feb", "03-Mar"),
                ("Period 2", "bad-token", "10-Mar"),
            ],
            anchor_year=2024,
        )

        self.assertIsNone(resolved[0].wc_date)
        self.assertEqual(resolved[0].we_date, "2024-03-03")
        self.assertIn(
            "period_wc_date_invalid:Period 1:31-Feb:2024",
            resolved[0].validation_flags,
        )
        self.assertIsNone(resolved[1].wc_date)
        self.assertEqual(resolved[1].we_date, "2024-03-10")
        self.assertIn(
            "period_wc_date_unparsed:Period 2:bad-token",
            resolved[1].validation_flags,
        )


if __name__ == "__main__":
    unittest.main()
