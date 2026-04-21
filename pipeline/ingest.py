from __future__ import annotations

from datetime import date
import re
from pathlib import Path
from typing import Any

import pandas as pd

from models.source_models import (
    ParsedSourceDocument,
    SourcePeriodAmount,
    ParsedSourceRow,
    PeriodColumnMetadata,
    SourceDocumentValidation,
)
from pipeline.parsing import DynamicPDFTableParser, ParsedPage
from utils.decorators import log_step, time_execution

_ROW_ID_WIDTH = 4
_SOURCE_PAGE_INDEX = 1
_STYLE_DESCRIPTION_HEADER = "STYLE DESCRIPTION"
_PACK_SIZE_PATTERN = re.compile(r"\b\d+\s*(PK|PP|PPK)\b", re.IGNORECASE)
_PAIR_PACK_EXTRACT_PATTERN = re.compile(r"(\d+)\s*PK", re.IGNORECASE)
_DEPARTMENT_PREFIX_PATTERN = re.compile(r"^(D\d+)\b\s*", re.IGNORECASE)
_TRAILING_NUMERIC_TOKEN_PATTERN = re.compile(r"^[\d,]+(?:\.\d+)?$")
_MONTH_COLUMNS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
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


def _normalize_description(value: str) -> str:
    """Collapse whitespace and lowercase descriptions for matching."""
    return re.sub(r"\s+", " ", value).strip().lower()


def _clean_text(value: str | None) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _coerce_optional_int(value: Any) -> int | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    return int(value)


def _coerce_optional_float(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    return float(value)


def _month_name_from_iso_date(value: Any) -> str | None:
    text = _clean_text(str(value) if value is not None else "")
    if not text:
        return None
    try:
        month_name = date.fromisoformat(text).strftime("%B")
    except ValueError:
        return None
    return month_name if month_name in _MONTH_COLUMNS else None


def _resolve_month_name(
    month_name: Any,
    wc_date: Any,
    we_date: Any,
) -> str | None:
    cleaned_month_name = _clean_text(str(month_name) if month_name is not None else "")
    if cleaned_month_name:
        normalized_month_name = cleaned_month_name.title()
        if normalized_month_name in _MONTH_COLUMNS:
            return normalized_month_name

    month_from_wc = _month_name_from_iso_date(wc_date)
    if month_from_wc is not None:
        return month_from_wc

    return _month_name_from_iso_date(we_date)


def _coerce_dict_of_ints(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    return {str(key): int(item) for key, item in value.items()}


def _coerce_dict_of_floats(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, float] = {}
    for key, item in value.items():
        numeric = _coerce_optional_float(item)
        if numeric is not None:
            result[str(key)] = numeric
    return result


def _coerce_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _coerce_period_amount_records(value: Any) -> list[SourcePeriodAmount]:
    if not isinstance(value, list):
        return []
    records: list[SourcePeriodAmount] = []
    for item in value:
        if isinstance(item, SourcePeriodAmount):
            records.append(item)
        elif isinstance(item, dict):
            records.append(SourcePeriodAmount.model_validate(item))
    return records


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


def _to_document_model(parsed_page: ParsedPage) -> ParsedSourceDocument:
    return ParsedSourceDocument(
        page_number=parsed_page.page_number,
        relevant_buyer_date=parsed_page.relevant_buyer_date,
        period_anchor_year=parsed_page.period_anchor_year,
        period_anchor_year_source=parsed_page.period_anchor_year_source,
        period_columns=[
            PeriodColumnMetadata(
                name=column.name,
                period_label=column.period_label or column.name,
                x_center=column.x_center,
                x_left=column.x_left,
                x_right=column.x_right,
                wc_raw=column.wc_raw,
                we_raw=column.we_raw,
                wc_date=column.wc_date,
                we_date=column.we_date,
                period_validation_flags=list(column.period_validation_flags),
                raw_start_date=column.raw_start_date,
                raw_end_date=column.raw_end_date,
                start_date=column.start_date,
                end_date=column.end_date,
                month_name=column.month_name,
                month_number=column.month_number,
            )
            for column in parsed_page.period_columns
        ],
        total_column=PeriodColumnMetadata(
            name=parsed_page.total_column.name,
            period_label=parsed_page.total_column.period_label,
            x_center=parsed_page.total_column.x_center,
            x_left=parsed_page.total_column.x_left,
            x_right=parsed_page.total_column.x_right,
            wc_raw=parsed_page.total_column.wc_raw,
            we_raw=parsed_page.total_column.we_raw,
            wc_date=parsed_page.total_column.wc_date,
            we_date=parsed_page.total_column.we_date,
            period_validation_flags=list(parsed_page.total_column.period_validation_flags),
            raw_start_date=parsed_page.total_column.raw_start_date,
            raw_end_date=parsed_page.total_column.raw_end_date,
            start_date=parsed_page.total_column.start_date,
            end_date=parsed_page.total_column.end_date,
            month_name=parsed_page.total_column.month_name,
            month_number=parsed_page.total_column.month_number,
        ),
        grand_total=dict(parsed_page.grand_total or {}),
        document_validation=SourceDocumentValidation(
            computed_totals=dict(parsed_page.document_validation.computed_totals),
            expected_totals=dict(parsed_page.document_validation.expected_totals),
            validation_flags=list(parsed_page.document_validation.validation_flags),
        ),
    )


def _parse_pdf_page(file_path: Path) -> ParsedPage:
    parser = DynamicPDFTableParser()
    return parser.parse_pdf(file_path, page_number=_SOURCE_PAGE_INDEX)


def _build_period_amount_records(
    period_amounts: dict[str, int],
    source_document: ParsedSourceDocument | None,
    ordered_period_amounts: list[int | None] | None = None,
) -> list[dict[str, Any]]:
    if not period_amounts and not ordered_period_amounts:
        return []

    if source_document is not None and ordered_period_amounts is not None:
        records: list[dict[str, Any]] = []
        for index, metadata in enumerate(source_document.period_columns):
            if index >= len(ordered_period_amounts):
                break
            amount = ordered_period_amounts[index]
            if amount is None:
                continue
            records.append(
                {
                    "period_id": metadata.name,
                    "period_label": metadata.period_label or metadata.name,
                    "wc_raw": metadata.wc_raw,
                    "we_raw": metadata.we_raw,
                    "wc_date": metadata.wc_date,
                    "we_date": metadata.we_date,
                    "period_validation_flags": list(metadata.period_validation_flags),
                    "raw_start_date": metadata.raw_start_date,
                    "raw_end_date": metadata.raw_end_date,
                    "start_date": metadata.start_date,
                    "end_date": metadata.end_date,
                    "month_name": metadata.month_name,
                    "month_number": metadata.month_number,
                    "pair_pack": None,
                    "adj_amount": None,
                    "amount": int(amount),
                }
            )
        return records

    records: list[dict[str, Any]] = []
    period_metadata_by_name = {
        column.name: column
        for column in (source_document.period_columns if source_document is not None else [])
    }

    for period_name, amount in period_amounts.items():
        metadata = period_metadata_by_name.get(period_name)
        records.append(
            {
                "period_id": period_name,
                "period_label": metadata.period_label if metadata is not None else period_name,
                "wc_raw": metadata.wc_raw if metadata is not None else None,
                "we_raw": metadata.we_raw if metadata is not None else None,
                "wc_date": metadata.wc_date if metadata is not None else None,
                "we_date": metadata.we_date if metadata is not None else None,
                "period_validation_flags": (
                    list(metadata.period_validation_flags) if metadata is not None else []
                ),
                "raw_start_date": metadata.raw_start_date if metadata is not None else None,
                "raw_end_date": metadata.raw_end_date if metadata is not None else None,
                "start_date": metadata.start_date if metadata is not None else None,
                "end_date": metadata.end_date if metadata is not None else None,
                "month_name": metadata.month_name if metadata is not None else None,
                "month_number": metadata.month_number if metadata is not None else None,
                "pair_pack": None,
                "adj_amount": None,
                "amount": amount,
            }
        )

    if source_document is not None:
        ordered_periods = {column.name: index for index, column in enumerate(source_document.period_columns)}
        records.sort(key=lambda item: ordered_periods.get(item["period_id"], len(ordered_periods)))

    return records


def _derive_monthly_values_from_period_records(frame: pd.DataFrame) -> pd.DataFrame:
    empty_months = pd.DataFrame(index=frame.index, columns=_MONTH_COLUMNS, dtype="float64")
    if "period_amount_records" not in frame.columns:
        return empty_months

    exploded_records = frame["period_amount_records"].explode()
    if exploded_records.empty:
        return empty_months

    normalized_records = exploded_records.dropna().map(
        lambda item: item.model_dump(mode="python")
        if isinstance(item, SourcePeriodAmount)
        else item
        if isinstance(item, dict)
        else {}
    )
    if normalized_records.empty:
        return empty_months

    records_frame = pd.DataFrame(normalized_records.tolist(), index=normalized_records.index)
    if "amount" not in records_frame.columns:
        return empty_months

    if "month_name" not in records_frame.columns:
        records_frame["month_name"] = None
    if "wc_date" not in records_frame.columns:
        records_frame["wc_date"] = None
    if "we_date" not in records_frame.columns:
        records_frame["we_date"] = None

    records_frame["resolved_month_name"] = records_frame.apply(
        lambda row: _resolve_month_name(
            row.get("month_name"),
            row.get("wc_date"),
            row.get("we_date"),
        ),
        axis=1,
    )
    records_frame["amount"] = pd.to_numeric(records_frame["amount"], errors="coerce")
    records_frame = records_frame[
        records_frame["resolved_month_name"].isin(_MONTH_COLUMNS)
    ].dropna(subset=["amount"])
    if records_frame.empty:
        return empty_months

    monthly_totals = (
        records_frame.groupby([records_frame.index, "resolved_month_name"])["amount"]
        .sum()
        .unstack("resolved_month_name")
        .reindex(index=frame.index)
        .reindex(columns=_MONTH_COLUMNS)
    )
    return monthly_totals.astype("float64")


def _normalize_period_record(record: Any) -> dict[str, Any] | None:
    if isinstance(record, SourcePeriodAmount):
        return record.model_dump(mode="python")
    if isinstance(record, dict):
        return dict(record)
    return None


def _enrich_period_amount_records(frame: pd.DataFrame) -> None:
    if "period_amount_records" not in frame.columns:
        return

    for row_index, raw_records in frame["period_amount_records"].items():
        if not isinstance(raw_records, list):
            continue

        row_pair_pack = _coerce_optional_int(frame.at[row_index, "pair_pack"])
        resolved_pair_pack = row_pair_pack if row_pair_pack is not None and row_pair_pack > 0 else 1
        enriched_records: list[dict[str, Any]] = []

        for raw_record in raw_records:
            normalized_record = _normalize_period_record(raw_record)
            if normalized_record is None:
                continue

            record_pair_pack = _coerce_optional_int(normalized_record.get("pair_pack"))
            if record_pair_pack is None or record_pair_pack <= 0:
                record_pair_pack = resolved_pair_pack

            amount_value = _coerce_optional_float(normalized_record.get("amount"))
            adj_amount_value = _coerce_optional_float(normalized_record.get("adj_amount"))
            if adj_amount_value is None and amount_value is not None:
                adj_amount_value = amount_value * float(record_pair_pack) / 12.0

            resolved_month_name = _resolve_month_name(
                normalized_record.get("month_name"),
                normalized_record.get("wc_date"),
                normalized_record.get("we_date"),
            )
            normalized_record["month_name"] = resolved_month_name
            normalized_record["pair_pack"] = record_pair_pack
            normalized_record["adj_amount"] = adj_amount_value
            enriched_records.append(normalized_record)

        frame.at[row_index, "period_amount_records"] = enriched_records


def add_pair_pack_adjustments(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copied dataframe with pair_pack and monthly adjusted columns."""
    frame = df.copy()
    frame.attrs = dict(df.attrs)

    if "Description" in frame.columns:
        description_series = frame["Description"]
    elif "raw_description" in frame.columns:
        description_series = frame["raw_description"]
    else:
        description_series = pd.Series(index=frame.index, dtype=object)

    extracted_pair_pack = description_series.fillna("").astype(str).str.extract(
        _PAIR_PACK_EXTRACT_PATTERN,
        expand=False,
    )
    frame["pair_pack"] = (
        pd.to_numeric(extracted_pair_pack, errors="coerce")
        .fillna(1)
        .astype("int64")
    )
    _enrich_period_amount_records(frame)

    monthly_values_from_columns = (
        frame.reindex(columns=_MONTH_COLUMNS)
        .apply(pd.to_numeric, errors="coerce")
    )
    monthly_values_from_records = _derive_monthly_values_from_period_records(frame)
    monthly_values = monthly_values_from_columns.combine_first(monthly_values_from_records).fillna(0.0)
    for month_name in _MONTH_COLUMNS:
        if month_name not in frame.columns:
            frame[month_name] = monthly_values[month_name]

    adjusted_values = monthly_values.mul(frame["pair_pack"], axis=0).div(12.0)
    adjusted_values.columns = [f"{column}_adj" for column in _MONTH_COLUMNS]
    frame = pd.concat([frame, adjusted_values], axis=1)
    frame.attrs = dict(df.attrs)

    return frame


def load_pdf(file_path: str | Path) -> pd.DataFrame:
    """Read page 2 of a PDF through the dynamic layout parser."""
    source_path = Path(file_path)
    if not source_path.exists():
        raise FileNotFoundError(f"PDF not found: {source_path}")

    parsed_page = _parse_pdf_page(source_path)
    source_document = _to_document_model(parsed_page)
    rows = [
        {
            "row_id": f"row-{index:0{_ROW_ID_WIDTH}d}",
            "dept_id": row.dept_id or "",
            "raw_description": row.style_description,
            "period_amounts": dict(row.amounts),
            "period_amount_records": _build_period_amount_records(
                dict(row.amounts),
                source_document,
                ordered_period_amounts=list(row.ordered_period_amounts),
            ),
            "row_total": row.row_total,
            "source_y": row.source_y,
            "source_top": row.source_top,
            "source_bottom": row.source_bottom,
            "validation_flags": list(row.validation_flags),
        }
        for index, row in enumerate(parsed_page.rows, start=1)
    ]

    frame = pd.DataFrame(
        rows,
        columns=[
            "row_id",
            "dept_id",
            "raw_description",
            "period_amounts",
            "period_amount_records",
            "row_total",
            "source_y",
            "source_top",
            "source_bottom",
            "validation_flags",
        ],
    )
    frame.attrs["source_document"] = source_document
    return add_pair_pack_adjustments(frame)


def filter_style_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Keep only style rows while preserving layout parser metadata columns."""
    required_columns = {"row_id", "raw_description"}
    missing_columns = required_columns.difference(df.columns)
    if missing_columns:
        missing_list = ", ".join(sorted(missing_columns))
        raise ValueError(f"Dataframe is missing required columns: {missing_list}")

    filtered_frame = df.copy()
    filtered_frame.attrs = dict(df.attrs)
    if "dept_id" not in filtered_frame.columns:
        filtered_frame["dept_id"] = ""

    extra_columns = [
        column
        for column in filtered_frame.columns
        if column not in {"row_id", "dept_id", "raw_description"}
    ]
    filtered_frame["dept_id"] = filtered_frame["dept_id"].map(_clean_text).str.upper()
    filtered_frame["raw_description"] = filtered_frame["raw_description"].map(_clean_text)

    cleaned_rows: list[dict[str, Any]] = []
    for record in filtered_frame.to_dict(orient="records"):
        if _is_header_or_metadata(record["raw_description"]):
            continue

        dept_id, raw_description = _extract_dept_and_style(
            record["raw_description"],
            record["dept_id"],
        )
        if not _is_style_candidate(raw_description):
            continue

        cleaned_record = {
            "row_id": str(record["row_id"]).strip(),
            "dept_id": dept_id or "",
            "raw_description": raw_description,
        }
        for column in extra_columns:
            cleaned_record[column] = record.get(column)
        cleaned_rows.append(cleaned_record)

    result = pd.DataFrame(
        cleaned_rows,
        columns=["row_id", "dept_id", "raw_description", *extra_columns],
    )
    result.attrs = dict(df.attrs)
    return result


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

        pair_pack = _coerce_optional_int(record.get("pair_pack"))
        monthly_values = _coerce_dict_of_floats(
            {
                month_name: record.get(month_name)
                for month_name in _MONTH_COLUMNS
            }
        )
        monthly_adjusted_values = _coerce_dict_of_floats(
            {
                f"{month_name}_adj": record.get(f"{month_name}_adj")
                for month_name in _MONTH_COLUMNS
            }
        )

        prepared_rows.append(
            ParsedSourceRow(
                row_id=row_id,
                dept_id=dept_id,
                raw_description=raw_description,
                canonical_description=_normalize_description(raw_description),
                period_amounts=_coerce_dict_of_ints(record.get("period_amounts")),
                period_amount_records=_coerce_period_amount_records(
                    record.get("period_amount_records")
                ),
                pair_pack=pair_pack if pair_pack is not None else 1,
                monthly_values=monthly_values,
                monthly_adjusted_values=monthly_adjusted_values,
                row_total=_coerce_optional_int(record.get("row_total")),
                source_y=_coerce_optional_float(record.get("source_y")),
                source_top=_coerce_optional_float(record.get("source_top")),
                source_bottom=_coerce_optional_float(record.get("source_bottom")),
                validation_flags=_coerce_string_list(record.get("validation_flags")),
            )
        )

    return prepared_rows


@time_execution
@log_step
def ingest_source_data(file_path: str | None = None) -> pd.DataFrame:
    """Return placeholder data or load structured style rows from page 2 of a PDF."""
    if file_path:
        return load_pdf(file_path)

    return add_pair_pack_adjustments(
        pd.DataFrame(
            [
                {
                    "row_id": "row-0001",
                    "dept_id": "D15",
                    "raw_description": "BS 5PK WHITE SPORT TERRY TL",
                    "period_amounts": {},
                    "period_amount_records": [],
                    "row_total": None,
                    "source_y": None,
                    "source_top": None,
                    "source_bottom": None,
                    "validation_flags": [],
                }
            ],
            columns=[
                "row_id",
                "dept_id",
                "raw_description",
                "period_amounts",
                "period_amount_records",
                "row_total",
                "source_y",
                "source_top",
                "source_bottom",
                "validation_flags",
            ],
        )
    )
