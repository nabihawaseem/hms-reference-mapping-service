from __future__ import annotations

import unittest
from pathlib import Path

from models.source_models import ParsedSourceDocument
from pipeline.ingest import load_pdf
from pipeline.parser import parse_source_records
from pipeline.parsing import DynamicPDFTableParser


_SAMPLE_PDF = (
    Path(__file__).resolve().parents[1]
    / "input"
    / "KEYLINES - AW26 SOCKS - INTERLOOP LIMITED.pdf"
)


class PDFLayoutParserTests(unittest.TestCase):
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
        self.assertEqual(parsed_page.period_columns[0].start_date, "01-Mar")
        self.assertEqual(parsed_page.period_columns[0].end_date, "28-Mar")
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
        self.assertIn("row_total", frame.columns)
        self.assertIn("validation_flags", frame.columns)
        self.assertIsInstance(frame.attrs.get("source_document"), ParsedSourceDocument)

    def test_parse_source_records_preserves_numeric_layout_fields(self) -> None:
        source_rows = parse_source_records(load_pdf(_SAMPLE_PDF))

        self.assertEqual(len(source_rows), 21)
        first_row = source_rows[0]
        self.assertEqual(first_row.row_total, 124000)
        self.assertEqual(first_row.period_amounts["Period 10"], 8800)
        self.assertEqual(first_row.validation_flags, [])


if __name__ == "__main__":
    unittest.main()
