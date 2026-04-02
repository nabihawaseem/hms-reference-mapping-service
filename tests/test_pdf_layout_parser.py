from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any

from models.source_models import ParsedSourceDocument
from pipeline.ingest import load_pdf
from pipeline.parser import parse_source_records
from pipeline.parsing import DynamicPDFTableParser
from pipeline.parsing.date_utils import parse_header_date_token


_SAMPLE_PDF = (
    Path(__file__).resolve().parents[1]
    / "tests"
    / "fixtures"
    / "KEYLINES - AW26 SOCKS - INTERLOOP LIMITED.pdf"
)


class _FakePDFPage:
    def __init__(self, words: list[dict[str, Any]]) -> None:
        self._words = words

    def extract_words(self, **_: Any) -> list[dict[str, Any]]:
        return list(self._words)


def _word(text: str, x0: float, y_center: float, width: float | None = None) -> dict[str, float | str]:
    resolved_width = width if width is not None else max(10.0, len(text) * 4.6)
    return {
        "text": text,
        "x0": float(x0),
        "x1": float(x0 + resolved_width),
        "top": float(y_center - 5.0),
        "bottom": float(y_center + 5.0),
    }


def _phrase_words(text: str, start_x: float, y_center: float) -> list[dict[str, float | str]]:
    words: list[dict[str, float | str]] = []
    current_x = start_x
    for token in text.split():
        token_width = max(8.0, len(token) * 4.6)
        words.append(_word(token, current_x, y_center, width=token_width))
        current_x += token_width + 4.0
    return words


def _build_synthetic_page(
    rows: list[dict[str, Any]],
) -> _FakePDFPage:
    words: list[dict[str, Any]] = []
    date_y = 70.0
    header_y = 100.0
    row_start_y = 130.0
    row_step = 22.0

    words.extend(_phrase_words("DEPT STYLE DESCRIPTION", 20.0, header_y))
    words.append(_word("Period", 380.0, header_y, width=26.0))
    words.append(_word("7", 410.0, header_y, width=8.0))
    words.append(_word("Period", 470.0, header_y, width=26.0))
    words.append(_word("8", 500.0, header_y, width=8.0))
    words.append(_word("Total", 560.0, header_y, width=24.0))

    words.append(_word("01-Mar", 388.0, date_y, width=26.0))
    words.append(_word("28-Mar", 418.0, date_y, width=26.0))
    words.append(_word("29-Mar", 478.0, date_y, width=26.0))
    words.append(_word("25-Apr", 508.0, date_y, width=26.0))

    period_1_total = 0
    period_2_total = 0
    overall_total = 0

    for index, row in enumerate(rows):
        row_y = row_start_y + index * row_step
        period_1 = int(row["period_1"])
        period_2 = int(row["period_2"])
        total = int(row.get("total", period_1 + period_2))

        words.append(_word(str(row["dept"]), 20.0, row_y, width=14.0))
        words.extend(_phrase_words(str(row["style"]), 70.0, row_y))

        aux_columns = row.get("aux_columns", [])
        if aux_columns:
            if aux_columns[0]:
                words.extend(_phrase_words(str(aux_columns[0]), 210.0, row_y))
            if len(aux_columns) > 1 and aux_columns[1]:
                words.extend(_phrase_words(str(aux_columns[1]), 330.0, row_y))

        words.append(_word(str(period_1), 390.0, row_y, width=18.0))
        words.append(_word(str(period_2), 480.0, row_y, width=18.0))
        words.append(_word(str(total), 570.0, row_y, width=24.0))

        period_1_total += period_1
        period_2_total += period_2
        overall_total += total

    grand_total_y = row_start_y + len(rows) * row_step
    words.extend(_phrase_words("Grand Total", 20.0, grand_total_y))
    words.append(_word(str(period_1_total), 390.0, grand_total_y, width=24.0))
    words.append(_word(str(period_2_total), 480.0, grand_total_y, width=24.0))
    words.append(_word(str(overall_total), 570.0, grand_total_y, width=30.0))

    return _FakePDFPage(words)


class PDFLayoutParserTests(unittest.TestCase):
    def _parse_synthetic_rows(self, rows: list[dict[str, Any]]) -> list[str]:
        parsed_page = DynamicPDFTableParser().parse_page(_build_synthetic_page(rows), page_number=0)
        return [row.style_description for row in parsed_page.rows]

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
        self.assertEqual(parsed_page.rows[0].style_description, "BS 5PK BLACK SPORT TERRY AS")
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
        self.assertEqual(frame.iloc[0]["raw_description"], "BS 5PK BLACK SPORT TERRY AS")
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

    def test_dynamic_parser_preserves_style_column_when_no_auxiliary_columns_exist(self) -> None:
        descriptions = self._parse_synthetic_rows(
            [
                {
                    "dept": "D15",
                    "style": "BS 5PK WHITE SPORT TERRY TL",
                    "period_1": 100,
                    "period_2": 200,
                },
                {
                    "dept": "D15",
                    "style": "BS 5PK BLUE SPORT TERRY AS",
                    "period_1": 120,
                    "period_2": 220,
                },
            ]
        )

        self.assertEqual(
            descriptions,
            [
                "BS 5PK WHITE SPORT TERRY TL",
                "BS 5PK BLUE SPORT TERRY AS",
            ],
        )

    def test_dynamic_parser_ignores_single_auxiliary_tbc_column(self) -> None:
        descriptions = self._parse_synthetic_rows(
            [
                {
                    "dept": "D15",
                    "style": "BS 5PK WHITE SPORT TERRY TL",
                    "aux_columns": ["TBC"],
                    "period_1": 100,
                    "period_2": 200,
                },
                {
                    "dept": "D15",
                    "style": "BS 5PK BLUE SPORT TERRY AS",
                    "aux_columns": ["TBC"],
                    "period_1": 120,
                    "period_2": 220,
                },
            ]
        )

        self.assertEqual(
            descriptions,
            [
                "BS 5PK WHITE SPORT TERRY TL",
                "BS 5PK BLUE SPORT TERRY AS",
            ],
        )

    def test_dynamic_parser_ignores_multiple_auxiliary_text_columns(self) -> None:
        descriptions = self._parse_synthetic_rows(
            [
                {
                    "dept": "D15",
                    "style": "BS 5PK SPORT TERRY AS STRIPE",
                    "aux_columns": ["Black / White / Grey", "PSCP"],
                    "period_1": 100,
                    "period_2": 200,
                },
                {
                    "dept": "D15",
                    "style": "BS 5PK TERRY QTR SOCK",
                    "aux_columns": ["Black / White / Grey", "PSCP"],
                    "period_1": 120,
                    "period_2": 220,
                },
            ]
        )

        self.assertEqual(
            descriptions,
            [
                "BS 5PK SPORT TERRY AS STRIPE",
                "BS 5PK TERRY QTR SOCK",
            ],
        )

    def test_dynamic_parser_ignores_sparse_auxiliary_columns(self) -> None:
        descriptions = self._parse_synthetic_rows(
            [
                {
                    "dept": "D15",
                    "style": "BS 5PK WHITE SPORT TERRY TL",
                    "period_1": 100,
                    "period_2": 200,
                },
                {
                    "dept": "D15",
                    "style": "BS 5PK BLUE SPORT TERRY AS",
                    "aux_columns": ["TBC"],
                    "period_1": 120,
                    "period_2": 220,
                },
                {
                    "dept": "D15",
                    "style": "BS 5PK SPORT TERRY AS STRIPE",
                    "aux_columns": ["Black / White / Grey", "PSCP"],
                    "period_1": 140,
                    "period_2": 240,
                },
                {
                    "dept": "D15",
                    "style": "BS 5PK TERRY QTR SOCK",
                    "aux_columns": ["", "PSCP"],
                    "period_1": 160,
                    "period_2": 260,
                },
            ]
        )

        self.assertEqual(
            descriptions,
            [
                "BS 5PK WHITE SPORT TERRY TL",
                "BS 5PK BLUE SPORT TERRY AS",
                "BS 5PK SPORT TERRY AS STRIPE",
                "BS 5PK TERRY QTR SOCK",
            ],
        )


if __name__ == "__main__":
    unittest.main()
