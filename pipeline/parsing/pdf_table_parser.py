from __future__ import annotations

import logging
from pathlib import Path

import pdfplumber

from .date_utils import AnchorYearResolution, resolve_anchor_year_from_document_text
from .geometry import cluster_rows, looks_like_grand_total
from .header import detect_header_structure, infer_period_columns, infer_total_column
from .models import Column, DocumentValidation, HeaderStructure, ParsedPage, ParsedRow, Word
from .rows import infer_text_column_starts, parse_grand_total, parse_row
from .validation import validate_document, validate_row
from utils.logger import get_logger


class DynamicPDFTableParser:
    """Parse a machine-generated PDF table from word-level layout information."""

    def __init__(
        self,
        y_tolerance: float = 3.5,
        x_merge_tolerance: float = 4.0,
        row_band_padding: float = 2.0,
        logger: logging.Logger | None = None,
    ) -> None:
        self.y_tolerance = y_tolerance
        self.x_merge_tolerance = x_merge_tolerance
        self.row_band_padding = row_band_padding
        self.logger = logger or get_logger(__name__)

    def parse_pdf(self, pdf_path: str | Path, page_number: int = 0) -> ParsedPage:
        """Open a PDF file, parse one page, and return structured table content."""
        with pdfplumber.open(str(pdf_path)) as pdf:
            if page_number >= len(pdf.pages):
                raise ValueError(
                    f"PDF page index {page_number} is out of range for a {len(pdf.pages)} page file."
                )
            anchor_resolution = self._resolve_anchor_year(pdf)
            parsed_page = self.parse_page(
                pdf.pages[page_number],
                page_number=page_number,
                anchor_year=anchor_resolution.anchor_year,
            )
            parsed_page.relevant_buyer_date = anchor_resolution.relevant_buyer_date
            parsed_page.period_anchor_year = anchor_resolution.anchor_year
            parsed_page.period_anchor_year_source = anchor_resolution.source
            parsed_page.document_validation.validation_flags.extend(
                anchor_resolution.validation_flags
            )
            return parsed_page

    def parse_page(
        self,
        page: pdfplumber.page.Page,
        page_number: int | None = None,
        *,
        anchor_year: int | None = None,
    ) -> ParsedPage:
        """Parse a single pdfplumber page into period columns, rows, totals, and validations."""
        words = self._clean_words(self._extract_words(page))
        header = self.detect_header_structure(words, anchor_year=anchor_year)

        body_words = [
            word
            for word in words
            if header.data_top - self.row_band_padding
            <= word.y_center
            <= header.data_bottom + self.row_band_padding
        ]
        row_groups = self.cluster_rows(body_words)

        rows: list[ParsedRow] = []
        grand_total: dict[str, int] | None = None
        first_numeric_x = min(column.x_left for column in header.period_columns)
        text_column_starts = infer_text_column_starts(
            [
                row_group
                for row_group in row_groups
                if not looks_like_grand_total(row_group)
            ],
            first_numeric_x,
        )

        for row_group in row_groups:
            if looks_like_grand_total(row_group):
                grand_total = self.parse_grand_total(
                    row_group,
                    header.period_columns,
                    header.total_column,
                )
                continue

            row = self.parse_row(
                row_group,
                header.period_columns,
                header.total_column,
                first_numeric_x,
                text_column_starts=text_column_starts,
            )
            if row is None:
                continue
            if not row.dept_id or not row.style_description:
                continue

            self.validate_row(row)
            rows.append(row)

        document_validation = self.validate_document(
            rows,
            header.period_columns,
            header.total_column,
            grand_total,
        )
        document_validation.validation_flags.extend(header.validation_flags)
        self.logger.info(
            "Parsed page %s with %s rows and %s document validation flags",
            page_number if page_number is not None else "?",
            len(rows),
            len(document_validation.validation_flags),
        )

        return ParsedPage(
            period_columns=header.period_columns,
            total_column=header.total_column,
            rows=rows,
            grand_total=grand_total,
            document_validation=document_validation,
            page_number=page_number,
            period_anchor_year=anchor_year,
        )

    def detect_header_structure(
        self,
        words: list[Word],
        *,
        anchor_year: int | None = None,
    ) -> HeaderStructure:
        """Detect the period header row, column boundaries, and body band on the page."""
        return detect_header_structure(
            words,
            y_tolerance=self.y_tolerance,
            logger=self.logger,
            anchor_year=anchor_year,
        )

    def infer_period_columns(self, header_row_words: list[Word]) -> list[Column]:
        """Infer the period columns from a clustered header row."""
        return infer_period_columns(header_row_words)

    def infer_total_column(self, header_row_words: list[Word], all_words: list[Word]) -> Column:
        """Infer the total column from header text or the rightmost numeric cluster."""
        return infer_total_column(header_row_words, all_words)

    def cluster_rows(self, words: list[Word]) -> list[list[Word]]:
        """Cluster words into row bands using the configured y tolerance."""
        return cluster_rows(words, y_tolerance=self.y_tolerance)

    def parse_row(
        self,
        row_words: list[Word],
        period_columns: list[Column],
        total_column: Column,
        first_numeric_x: float,
        text_column_starts: list[float] | None = None,
    ) -> ParsedRow | None:
        """Parse a single clustered row into descriptor text and numeric period values."""
        return parse_row(
            row_words,
            period_columns,
            total_column,
            first_numeric_x,
            text_column_starts=text_column_starts,
        )

    def parse_grand_total(
        self,
        row_words: list[Word],
        period_columns: list[Column],
        total_column: Column,
    ) -> dict[str, int]:
        """Parse the dedicated grand total row."""
        return parse_grand_total(row_words, period_columns, total_column)

    def validate_row(self, row: ParsedRow) -> None:
        """Validate that a row's numeric period sum matches its row total."""
        validate_row(row)

    def validate_document(
        self,
        rows: list[ParsedRow],
        period_columns: list[Column],
        total_column: Column,
        grand_total: dict[str, int] | None,
    ) -> DocumentValidation:
        """Validate computed row totals against the parsed grand total row."""
        return validate_document(rows, period_columns, total_column, grand_total)

    def _extract_words(self, page: pdfplumber.page.Page) -> list[Word]:
        raw_words = page.extract_words(
            x_tolerance=self.x_merge_tolerance,
            y_tolerance=1,
            keep_blank_chars=False,
            use_text_flow=False,
            extra_attrs=[],
        )
        return [self._to_word(raw_word) for raw_word in raw_words]

    def _to_word(self, raw_word: dict[str, object]) -> Word:
        return Word(
            text=str(raw_word["text"]).strip(),
            x0=float(raw_word["x0"]),
            x1=float(raw_word["x1"]),
            top=float(raw_word["top"]),
            bottom=float(raw_word["bottom"]),
        )

    def _clean_words(self, words: list[Word]) -> list[Word]:
        return [word for word in words if word.text]

    def _resolve_anchor_year(self, pdf: pdfplumber.pdf.PDF) -> AnchorYearResolution:
        document_text = self._extract_document_text(pdf)
        return resolve_anchor_year_from_document_text(document_text)

    def _extract_document_text(self, pdf: pdfplumber.pdf.PDF) -> str:
        fragments: list[str] = []
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            if page_text:
                fragments.append(page_text)
        return "\n".join(fragments)
