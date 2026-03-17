from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from models.source_models import ParsedSourceRow
from utils.decorators import log_step, time_execution

_ROW_ID_WIDTH = 4


def _normalize_description(value: str) -> str:
    """Collapse whitespace and lowercase descriptions for matching."""
    return re.sub(r"\s+", " ", value).strip().lower()


def _extract_lines_with_pdfplumber(file_path: Path) -> list[str]:
    import pdfplumber

    lines: list[str] = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            lines.extend(page_text.splitlines())
    return lines


def _extract_lines_with_pypdf2(file_path: Path) -> list[str]:
    from PyPDF2 import PdfReader

    reader = PdfReader(str(file_path))
    lines: list[str] = []
    for page in reader.pages:
        page_text = page.extract_text() or ""
        lines.extend(page_text.splitlines())
    return lines


def _extract_pdf_lines(file_path: Path) -> list[str]:
    """Extract non-empty text lines from a PDF using an available backend."""
    extraction_errors: list[str] = []

    for extractor in (_extract_lines_with_pdfplumber, _extract_lines_with_pypdf2):
        try:
            raw_lines = extractor(file_path)
            return [re.sub(r"\s+", " ", line).strip() for line in raw_lines if line.strip()]
        except ImportError as exc:
            extraction_errors.append(str(exc))

    raise ImportError(
        "PDF ingestion requires `pdfplumber` or `PyPDF2`. "
        f"Install one of them before calling load_pdf(). Details: {extraction_errors}"
    )


def load_pdf(file_path: str | Path) -> pd.DataFrame:
    """Read a PDF and return extracted product-description rows."""
    source_path = Path(file_path)
    if not source_path.exists():
        raise FileNotFoundError(f"PDF not found: {source_path}")

    descriptions = _extract_pdf_lines(source_path)
    rows = [
        {
            "row_id": f"row-{index:0{_ROW_ID_WIDTH}d}",
            "raw_description": description,
        }
        for index, description in enumerate(descriptions, start=1)
    ]

    return pd.DataFrame(rows, columns=["row_id", "raw_description"])


def prepare_source_rows(df: pd.DataFrame) -> list[ParsedSourceRow]:
    """Convert dataframe rows into ParsedSourceRow models."""
    required_columns = {"row_id", "raw_description"}
    missing_columns = required_columns.difference(df.columns)
    if missing_columns:
        missing_list = ", ".join(sorted(missing_columns))
        raise ValueError(f"Dataframe is missing required columns: {missing_list}")

    prepared_rows: list[ParsedSourceRow] = []
    for record in df.loc[:, ["row_id", "raw_description"]].to_dict(orient="records"):
        row_id = str(record["row_id"]).strip()
        raw_description = str(record["raw_description"]).strip()
        if not row_id or not raw_description:
            continue

        prepared_rows.append(
            ParsedSourceRow(
                row_id=row_id,
                raw_description=raw_description,
                canonical_description=_normalize_description(raw_description),
            )
        )

    return prepared_rows


@time_execution
@log_step
def ingest_source_data(file_path: str | None = None) -> pd.DataFrame:
    """Return placeholder data or load a PDF when a file path is supplied."""
    if file_path:
        return load_pdf(file_path)

    return pd.DataFrame(
        [
            {
                "row_id": "row-0001",
                "raw_description": "Placeholder red single pack item",
            }
        ],
        columns=["row_id", "raw_description"],
    )
