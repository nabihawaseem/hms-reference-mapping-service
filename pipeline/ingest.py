from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from models.source_models import ParsedSourceRow
from utils.decorators import log_step, time_execution

_ROW_ID_WIDTH = 4
_SOURCE_PAGE_INDEX = 1
_STYLE_DESCRIPTION_HEADER = "STYLE DESCRIPTION"
_PACK_SIZE_PATTERN = re.compile(r"\b\d+\s*(PK|PP|PPK)\b", re.IGNORECASE)
_STYLE_ROW_PATTERN = re.compile(r"\b\d+PK\b", re.IGNORECASE)
_DEPARTMENT_PREFIX_PATTERN = re.compile(r"^(D\d+)\b\s*", re.IGNORECASE)
_TRAILING_NUMERIC_TOKEN_PATTERN = re.compile(r"^[\d,]+(?:\.\d+)?$")
_HEADER_PATTERNS = (
    re.compile(r"\bSUPPLIER\b", re.IGNORECASE),
    re.compile(r"\bQTYEUROPE\b", re.IGNORECASE),
    re.compile(r"\bDEPT\s+STYLE\s+DESCRIPTION\b", re.IGNORECASE),
    re.compile(r"\bAW26\s+SOCKS\s+KEYLINES\b", re.IGNORECASE),
)
_PROGRAM_TERMS = (
    "PRIMARK COTTON PROJECT",
    "RECYCLED POLYESTER",
)
_NON_STYLE_TERMS = (
    "FLATSEAM",
    "COMFORT TOE",
)
_COLOR_TERMS = (
    "BLACK",
    "WHITE",
    "GREY",
    "GRAY",
    "NAVY",
    "BLUE",
    "RED",
    "GREEN",
    "BROWN",
    "YELLOW",
    "PURPLE",
    "PINK",
    "MULTI",
)
_ROW_GROUP_TOLERANCE = 3.0
_SEGMENT_GAP_THRESHOLD = 18.0


def _normalize_description(value: str) -> str:
    """Collapse whitespace and lowercase descriptions for matching."""
    return re.sub(r"\s+", " ", value).strip().lower()


def _clean_text(value: str | None) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _strip_trailing_numeric_tokens(value: str) -> str:
    tokens = value.split()
    while tokens and _TRAILING_NUMERIC_TOKEN_PATTERN.fullmatch(tokens[-1]):
        tokens.pop()
    return " ".join(tokens)


def _remove_known_trailing_terms(value: str) -> str:
    cleaned = value
    for removable_term in (*_NON_STYLE_TERMS, *_PROGRAM_TERMS):
        pattern = re.compile(rf"\b{re.escape(removable_term)}\b", re.IGNORECASE)
        cleaned = pattern.split(cleaned, maxsplit=1)[0].strip()
    return cleaned


def _remove_duplicate_trailing_color(value: str) -> str:
    tokens = value.split()
    if not tokens:
        return value

    trailing_token = tokens[-1].upper()
    if trailing_token not in _COLOR_TERMS:
        return value

    prefix = " ".join(tokens[:-1]).upper()
    if re.search(rf"\b{re.escape(trailing_token)}\b", prefix):
        return " ".join(tokens[:-1]).strip()

    return value


def _extract_dept_and_style(raw_value: str, dept_id: str | None = None) -> tuple[str | None, str]:
    cleaned = _clean_text(raw_value)
    cleaned_dept = _clean_text(dept_id).upper() or None

    match = _DEPARTMENT_PREFIX_PATTERN.match(cleaned)
    if match:
        cleaned_dept = match.group(1).upper()
        cleaned = cleaned[match.end():].strip()

    cleaned = _strip_trailing_numeric_tokens(cleaned)
    cleaned = _remove_known_trailing_terms(cleaned)
    cleaned = _remove_duplicate_trailing_color(cleaned)
    cleaned = _clean_text(cleaned)
    return cleaned_dept, cleaned


def _is_header_or_metadata(value: str) -> bool:
    upper_value = _clean_text(value).upper()
    if upper_value in {_STYLE_DESCRIPTION_HEADER, "GRAND TOTAL"}:
        return True
    if upper_value.startswith("GRAND TOTAL"):
        return True
    return any(pattern.search(value) for pattern in _HEADER_PATTERNS)


def _is_style_candidate(value: str) -> bool:
    if not value or _is_header_or_metadata(value):
        return False
    return bool(_PACK_SIZE_PATTERN.search(value))


def _build_style_row(dept_value: str | None, style_value: str | None) -> dict[str, str] | None:
    dept_id, raw_description = _extract_dept_and_style(style_value or "", dept_value)
    if not dept_id and not raw_description:
        return None
    if not _is_style_candidate(raw_description):
        return None

    return {
        "dept_id": dept_id or "",
        "raw_description": raw_description,
    }


def _extract_style_rows_with_tables(page: object) -> list[dict[str, str]]:
    extracted_rows: list[dict[str, str]] = []

    for table in page.extract_tables() or []:
        if not table:
            continue

        dept_column_index: int | None = None
        style_column_index: int | None = None

        for row in table:
            cleaned_row = [_clean_text(cell) for cell in row]
            if dept_column_index is None or style_column_index is None:
                if any("DEPT" in cell.upper() for cell in cleaned_row) and any(
                    _STYLE_DESCRIPTION_HEADER in cell.upper() for cell in cleaned_row
                ):
                    for column_index, cell in enumerate(cleaned_row):
                        upper_cell = cell.upper()
                        if "DEPT" in upper_cell:
                            dept_column_index = column_index
                        if _STYLE_DESCRIPTION_HEADER in upper_cell:
                            style_column_index = column_index
                    continue

            if dept_column_index is not None and style_column_index is not None:
                if max(dept_column_index, style_column_index) >= len(cleaned_row):
                    continue
                style_row = _build_style_row(
                    cleaned_row[dept_column_index],
                    cleaned_row[style_column_index],
                )
                if style_row is not None:
                    extracted_rows.append(style_row)
                continue

            if len(cleaned_row) >= 2:
                style_row = _build_style_row(cleaned_row[0], cleaned_row[1])
                if style_row is not None:
                    extracted_rows.append(style_row)

    return extracted_rows


def _group_page_words(words: list[dict[str, object]]) -> list[list[dict[str, object]]]:
    sorted_words = sorted(
        words,
        key=lambda word: (float(word.get("top", 0.0)), float(word.get("x0", 0.0))),
    )

    grouped_rows: list[list[dict[str, object]]] = []
    current_row: list[dict[str, object]] = []
    current_top: float | None = None

    for word in sorted_words:
        word_top = float(word.get("top", 0.0))
        if current_top is None or abs(word_top - current_top) <= _ROW_GROUP_TOLERANCE:
            current_row.append(word)
            current_top = word_top if current_top is None else (current_top + word_top) / 2
            continue

        grouped_rows.append(sorted(current_row, key=lambda item: float(item.get("x0", 0.0))))
        current_row = [word]
        current_top = word_top

    if current_row:
        grouped_rows.append(sorted(current_row, key=lambda item: float(item.get("x0", 0.0))))

    return grouped_rows


def _split_row_segments(row_words: list[dict[str, object]]) -> list[str]:
    if not row_words:
        return []

    segments: list[list[dict[str, object]]] = [[row_words[0]]]
    previous_x1 = float(row_words[0].get("x1", row_words[0].get("x0", 0.0)))

    for word in row_words[1:]:
        current_x0 = float(word.get("x0", 0.0))
        gap = current_x0 - previous_x1
        if gap > _SEGMENT_GAP_THRESHOLD:
            segments.append([word])
        else:
            segments[-1].append(word)
        previous_x1 = float(word.get("x1", current_x0))

    return [
        " ".join(_clean_text(word.get("text")) for word in segment).strip()
        for segment in segments
        if segment
    ]


def _extract_style_rows_with_words(page: object) -> list[dict[str, str]]:
    words = page.extract_words(
        keep_blank_chars=False,
        use_text_flow=True,
        x_tolerance=2,
        y_tolerance=2,
    )
    if not words:
        return []

    grouped_rows = _group_page_words(words)
    extracted_rows: list[dict[str, str]] = []

    for row_words in grouped_rows:
        row_text = " ".join(_clean_text(word.get("text")) for word in row_words).strip()
        if _is_header_or_metadata(row_text):
            continue

        row_segments = _split_row_segments(row_words)
        if len(row_segments) >= 2 and re.fullmatch(r"D\d+", row_segments[0], re.IGNORECASE):
            style_row = _build_style_row(row_segments[0], row_segments[1])
            if style_row is not None:
                extracted_rows.append(style_row)
                continue

        style_row = _build_style_row(None, row_text)
        if style_row is not None:
            extracted_rows.append(style_row)

    return extracted_rows


def _extract_style_rows_with_pdfplumber(file_path: Path) -> list[dict[str, str]]:
    import pdfplumber

    with pdfplumber.open(file_path) as pdf:
        if len(pdf.pages) <= _SOURCE_PAGE_INDEX:
            raise ValueError(
                f"PDF does not contain page {_SOURCE_PAGE_INDEX + 1} for style extraction."
            )

        page = pdf.pages[_SOURCE_PAGE_INDEX]
        table_rows = _extract_style_rows_with_tables(page)
        if table_rows:
            return table_rows

        word_rows = _extract_style_rows_with_words(page)
        if word_rows:
            return word_rows

        page_text = page.extract_text() or ""
        return _extract_style_rows_with_text(page_text)


def _extract_style_rows_with_text(page_text: str) -> list[dict[str, str]]:
    extracted_rows: list[dict[str, str]] = []

    for raw_line in page_text.splitlines():
        cleaned_line = _clean_text(raw_line)
        if _is_header_or_metadata(cleaned_line):
            continue

        style_row = _build_style_row(None, cleaned_line)
        if style_row is not None:
            extracted_rows.append(style_row)

    return extracted_rows


def _extract_style_rows_with_pypdf2(file_path: Path) -> list[dict[str, str]]:
    from PyPDF2 import PdfReader

    reader = PdfReader(str(file_path))
    if len(reader.pages) <= _SOURCE_PAGE_INDEX:
        raise ValueError(
            f"PDF does not contain page {_SOURCE_PAGE_INDEX + 1} for style extraction."
        )

    page_text = reader.pages[_SOURCE_PAGE_INDEX].extract_text() or ""
    return _extract_style_rows_with_text(page_text)


def _extract_pdf_rows(file_path: Path) -> list[dict[str, str]]:
    """Extract dept and style-description rows from page 2 of the PDF."""
    extraction_errors: list[str] = []

    for extractor in (
        _extract_style_rows_with_pdfplumber,
        _extract_style_rows_with_pypdf2,
    ):
        try:
            rows = extractor(file_path)
            if rows:
                return rows
            extraction_errors.append(f"{extractor.__name__} returned 0 rows")
        except ImportError as exc:
            extraction_errors.append(str(exc))
        except Exception as exc:
            extraction_errors.append(str(exc))

    raise ValueError(
        "Unable to extract dept/style rows from page 2 of the PDF. "
        f"Details: {extraction_errors}"
    )


def load_pdf(file_path: str | Path) -> pd.DataFrame:
    """Read a PDF and return dept/style-description rows from page 2 only."""
    source_path = Path(file_path)
    if not source_path.exists():
        raise FileNotFoundError(f"PDF not found: {source_path}")

    extracted_rows = _extract_pdf_rows(source_path)
    rows = [
        {
            "row_id": f"row-{index:0{_ROW_ID_WIDTH}d}",
            "dept_id": row["dept_id"],
            "raw_description": row["raw_description"],
        }
        for index, row in enumerate(extracted_rows, start=1)
    ]

    return pd.DataFrame(rows, columns=["row_id", "dept_id", "raw_description"])


def filter_style_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Keep only dept/style rows and remove metadata before parsing."""
    required_columns = {"row_id", "raw_description"}
    missing_columns = required_columns.difference(df.columns)
    if missing_columns:
        missing_list = ", ".join(sorted(missing_columns))
        raise ValueError(f"Dataframe is missing required columns: {missing_list}")

    filtered_frame = df.copy()
    if "dept_id" not in filtered_frame.columns:
        filtered_frame["dept_id"] = ""

    filtered_frame = filtered_frame.loc[:, ["row_id", "dept_id", "raw_description"]].copy()
    filtered_frame["dept_id"] = filtered_frame["dept_id"].map(_clean_text).str.upper()
    filtered_frame["raw_description"] = filtered_frame["raw_description"].map(_clean_text)

    cleaned_rows: list[dict[str, str]] = []
    for record in filtered_frame.to_dict(orient="records"):
        if _is_header_or_metadata(record["raw_description"]):
            continue

        dept_id, raw_description = _extract_dept_and_style(
            record["raw_description"],
            record["dept_id"],
        )
        if not _is_style_candidate(raw_description):
            continue

        cleaned_rows.append(
            {
                "row_id": str(record["row_id"]).strip(),
                "dept_id": dept_id or "",
                "raw_description": raw_description,
            }
        )

    return pd.DataFrame(cleaned_rows, columns=["row_id", "dept_id", "raw_description"])


def prepare_source_rows(df: pd.DataFrame) -> list[ParsedSourceRow]:
    """Convert dataframe rows into ParsedSourceRow models."""
    required_columns = {"row_id", "raw_description"}
    missing_columns = required_columns.difference(df.columns)
    if missing_columns:
        missing_list = ", ".join(sorted(missing_columns))
        raise ValueError(f"Dataframe is missing required columns: {missing_list}")

    prepared_rows: list[ParsedSourceRow] = []
    for record in df.to_dict(orient="records"):
        row_id = str(record["row_id"]).strip()
        raw_description = str(record["raw_description"]).strip()
        dept_id = _clean_text(record.get("dept_id")).upper() or None
        if not row_id or not raw_description:
            continue

        prepared_rows.append(
            ParsedSourceRow(
                row_id=row_id,
                dept_id=dept_id,
                raw_description=raw_description,
                canonical_description=_normalize_description(raw_description),
            )
        )

    return prepared_rows


@time_execution
@log_step
def ingest_source_data(file_path: str | None = None) -> pd.DataFrame:
    """Return placeholder data or load dept/style rows from page 2 of a PDF."""
    if file_path:
        return load_pdf(file_path)

    return pd.DataFrame(
        [
            {
                "row_id": "row-0001",
                "dept_id": "D15",
                "raw_description": "BS 5PK WHITE SPORT TERRY TL",
            }
        ],
        columns=["row_id", "dept_id", "raw_description"],
    )
