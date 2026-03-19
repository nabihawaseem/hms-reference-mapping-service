from __future__ import annotations

import unittest
from pathlib import Path

from models.source_models import ParsedSourceDocument
from pipeline.ingest import load_pdf
from pipeline.parser import parse_source_records
from pipeline.parsing import DynamicPDFTableParser
from pipeline.parsing.date_utils import parse_header_date_token


_SAMPLE_PDF = (
    Path(__file__).resolve().parents[1]
    / "input"
    / "KEYLINES - AW26 SOCKS - INTERLOOP LIMITED.pdf"
)


class PDFLayoutParserTests(unittest.TestCase):
    def test_parse_header_date_token_uses_start_month_metadata(self) -> None:
        parsed_token = parse_header_date_token("29-Mar")

        assert parsed_token is not None
        self.assertEqual(parsed_token.normalized_value, "29-Mar")
        self.assertEqual(parsed_token.month_number, 3)
        self.assertEqual(parsed_token.month_name, "March")

    def test_dynamic_parser_extracts_columns_rows_and_grand_total(self) -> None:
        parsed_page = DynamicPDFTableParser().parse_pdf(_SAMPLE_PDF, page_number=1)

        self.assertEqual(
            [column.name for column in parsed_page.period_columns],
            [
                "Period 7",
                "Period 8",
                "Period 9",
                "Period 10",
                "Period 11",
                "Period 12",
                "Period 13",
                "Period 1",
                "Period 2",
                "Period 3",
            ],
        )
        self.assertEqual(len(parsed_page.rows), 21)
        self.assertIsNotNone(parsed_page.grand_total)
        assert parsed_page.grand_total is not None
        self.assertEqual(parsed_page.period_columns[0].month_name, "March")
        self.assertEqual(parsed_page.period_columns[1].month_name, "March")
        self.assertEqual(parsed_page.period_columns[2].month_name, "April")
        self.assertEqual(parsed_page.period_columns[0].start_date, "01-Mar")
        self.assertEqual(parsed_page.period_columns[0].end_date, "28-Mar")
        self.assertEqual(parsed_page.period_columns[1].start_date, "29-Mar")
        self.assertEqual(parsed_page.period_columns[1].end_date, "25-Apr")
        self.assertEqual(parsed_page.period_columns[-1].end_date, "05-Dec")
        self.assertEqual(parsed_page.rows[0].dept_id, "D15")
        self.assertEqual(parsed_page.rows[0].row_total, 124000)
        self.assertEqual(parsed_page.rows[0].amounts["Period 10"], 8800)
        self.assertEqual(parsed_page.grand_total["Total"], 11379424)
        self.assertEqual(
            parsed_page.document_validation.validation_flags,
            [
                "grand_total_mismatch:Period 9:1828810!=1828809",
                "grand_total_mismatch:Period 13:1758486!=1758487",
            ],
        )

    def test_load_pdf_attaches_document_metadata(self) -> None:
        frame = load_pdf(_SAMPLE_PDF)

        self.assertEqual(len(frame), 21)
        self.assertIn("period_amounts", frame.columns)
        self.assertIn("period_amount_records", frame.columns)
        self.assertIn("row_total", frame.columns)
        self.assertIn("validation_flags", frame.columns)
        self.assertIsInstance(frame.attrs.get("source_document"), ParsedSourceDocument)
        source_document = frame.attrs["source_document"]
        self.assertEqual(source_document.period_columns[1].month_name, "March")
        self.assertEqual(source_document.period_columns[2].month_name, "April")

    def test_parse_source_records_preserves_numeric_layout_fields(self) -> None:
        source_rows = parse_source_records(load_pdf(_SAMPLE_PDF))

        self.assertEqual(len(source_rows), 21)
        first_row = source_rows[0]
        self.assertEqual(first_row.row_total, 124000)
        self.assertEqual(first_row.period_amounts["Period 10"], 8800)
        self.assertEqual(first_row.validation_flags, [])
        self.assertTrue(first_row.period_amount_records)
        period_10_record = next(
            record for record in first_row.period_amount_records if record.period_id == "Period 10"
        )
        self.assertEqual(period_10_record.start_date, "24-May")
        self.assertEqual(period_10_record.end_date, "20-Jun")
        self.assertEqual(period_10_record.month_name, "May")
        self.assertEqual(period_10_record.amount, 8800)


if __name__ == "__main__":
    unittest.main()
