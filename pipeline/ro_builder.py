from __future__ import annotations

from io import BytesIO
from datetime import date
from pathlib import Path
from typing import BinaryIO

import pandas as pd
from pydantic import BaseModel, Field

from models.match_models import MatchResult, ReviewedMatch, reviewed_match_from_result
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from utils.decorators import log_step, time_execution

MST_SHEET = "HOMS_ROENTRY_MST"
DTL_SHEET = "HOMS_ROENTRY_DTL"
SUB_SHEET = "HOMS_ROENTRY_SUB"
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
_MONTH_ADJ_COLUMNS = tuple(f"{month_name}_adj" for month_name in _MONTH_COLUMNS)

_MST_COLUMNS = [
    "ROENTRY_ID",
    "SOURCE_ROW_ID",
    "MATCH_STATUS",
    "REVIEW_ACTION",
    "REVIEW_STATUS",
    "SELECTED_PROXY_ID",
    "PROXY_CODE",
    "PROG_ID",
    "GEN_IDS",
    "GEN_ID_STATUS",
    "NDL_ID",
    "NDL_DESC",
    "PRODCATG_ID",
    "MATCH_CONFIDENCE",
    "MATCH_REASON",
    "REVIEW_NOTE",
]
_DTL_COLUMNS = [
    "ROENTRY_ID",
    "SOURCE_ROW_ID",
    "RAW_DESCRIPTION",
    "CANONICAL_DESCRIPTION",
    "PACK_SIZE",
    "PAIR_PACK",
    *_MONTH_COLUMNS,
    *_MONTH_ADJ_COLUMNS,
    "COLOR",
    "SEGMENT",
    "LENGTH_CATEGORY",
    "FEATURES",
    "SELECTED_PROXY_DESCRIPTION",
    "SELECTED_PROXY_CANONICAL_DESCRIPTION",
    "SELECTED_PROXY_PACK_SIZE",
    "SELECTED_PROXY_COLOR",
    "SELECTED_PROXY_SEGMENT",
    "SELECTED_PROXY_LENGTH_CATEGORY",
    "SELECTED_PROXY_FEATURES",
    "MATCH_CONFIDENCE",
    "MATCH_REASON",
]
_SUB_COLUMNS = [
    "ROENTRY_ID",
    "SOURCE_ROW_ID",
    "LINE_NO",
    "CANDIDATE_PROXY_ID",
    "CANDIDATE_PROXY_CODE",
    "CANDIDATE_DESCRIPTION",
    "CANDIDATE_RANK",
    "CANDIDATE_SCORE",
    "IS_SELECTED",
    "MATCHED_ATTRIBUTES",
    "MISSING_ATTRIBUTES",
    "CONFLICTING_ATTRIBUTES",
]


class ROEntryMstPayload(BaseModel):
    row_id: str
    proxy_id: int
    proxy_code: str
    prog_id: int | None = None
    gen_ids: list[int] = Field(default_factory=list)
    gen_id_status: str | None = None
    ndl_id: int | None = None
    ndl_desc: str | None = None
    prodcatg_id: int | None = None
    status: str


class ROEntryDtlPayload(BaseModel):
    row_id: str
    raw_description: str
    canonical_description: str
    confidence: float
    reason: str


class ROEntrySubPayload(BaseModel):
    row_id: str
    selected_proxy: int
    top_candidate_proxy_ids: list[int] = Field(default_factory=list)
    matched_attributes: list[str] = Field(default_factory=list)


class ROPayload(BaseModel):
    row_id: str
    roentry_mst: ROEntryMstPayload
    roentry_dtl: ROEntryDtlPayload
    roentry_sub: ROEntrySubPayload


def _join_list(values: list[str]) -> str:
    return " | ".join(values)


def _join_int_list(values: list[int]) -> str:
    return " | ".join(str(value) for value in values)


def _build_roentry_id(row_id: str) -> str:
    return f"RO_{row_id}"


def _month_name_from_period_record(record: object) -> str | None:
    wc_date_value = str(getattr(record, "wc_date", "") or "").strip()
    if wc_date_value:
        try:
            return date.fromisoformat(wc_date_value).strftime("%B")
        except ValueError:
            pass

    we_date_value = str(getattr(record, "we_date", "") or "").strip()
    if we_date_value:
        try:
            return date.fromisoformat(we_date_value).strftime("%B")
        except ValueError:
            pass

    month_name = str(getattr(record, "month_name", "") or "").strip()
    if month_name in _MONTH_COLUMNS:
        return month_name

    return None


def _legacy_month_values(source_row: ParsedSourceRow) -> dict[str, float | None]:
    return {
        month_name: source_row.monthly_values.get(month_name)
        for month_name in _MONTH_COLUMNS
    }


def _legacy_adjusted_month_values(source_row: ParsedSourceRow) -> dict[str, float | None]:
    return {
        month_name: source_row.monthly_adjusted_values.get(f"{month_name}_adj")
        for month_name in _MONTH_COLUMNS
    }


def _month_values_from_period_records(source_row: ParsedSourceRow) -> dict[str, float | None]:
    month_values: dict[str, float | None] = {month_name: None for month_name in _MONTH_COLUMNS}

    for record in source_row.period_amount_records:
        month_name = _month_name_from_period_record(record)
        if month_name is None:
            continue

        amount = float(record.amount)
        current_value = month_values[month_name]
        if current_value is None:
            month_values[month_name] = amount
            continue
        month_values[month_name] = current_value + amount

    return month_values


def _adjusted_month_values_from_period_records(
    source_row: ParsedSourceRow,
    month_values: dict[str, float | None],
) -> dict[str, float | None]:
    adjusted_values: dict[str, float | None] = {month_name: None for month_name in _MONTH_COLUMNS}
    pair_pack = source_row.pair_pack if source_row.pair_pack > 0 else 1

    for record in source_row.period_amount_records:
        month_name = _month_name_from_period_record(record)
        if month_name is None:
            continue

        adj_amount = record.adj_amount
        if adj_amount is None:
            adj_amount = float(record.amount) * float(pair_pack) / 12.0

        current_value = adjusted_values[month_name]
        if current_value is None:
            adjusted_values[month_name] = float(adj_amount)
            continue
        adjusted_values[month_name] = current_value + float(adj_amount)

    for month_name in _MONTH_COLUMNS:
        if adjusted_values[month_name] is None and month_values[month_name] is not None:
            adjusted_values[month_name] = float(month_values[month_name]) * float(pair_pack) / 12.0

    return adjusted_values


def _coerce_reviewed_match(match_result: MatchResult | ReviewedMatch) -> ReviewedMatch:
    if isinstance(match_result, ReviewedMatch):
        return match_result

    return reviewed_match_from_result(match_result)


def _selected_candidate(match_result: ReviewedMatch):
    if match_result.selected_proxy is None:
        return None

    return next(
        (
            candidate
            for candidate in match_result.top_candidates
            if candidate.proxy_id == match_result.selected_proxy
        ),
        None,
    )


def _candidate_rows(match_result: ReviewedMatch) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    seen_proxy_ids: set[int] = set()
    roentry_id = _build_roentry_id(match_result.row_id)

    for line_no, candidate in enumerate(match_result.top_candidates, start=1):
        seen_proxy_ids.add(candidate.proxy_id)
        rows.append(
            {
                "ROENTRY_ID": roentry_id,
                "SOURCE_ROW_ID": match_result.row_id,
                "LINE_NO": line_no,
                "CANDIDATE_PROXY_ID": candidate.proxy_id,
                "CANDIDATE_RANK": candidate.rank,
                "CANDIDATE_SCORE": candidate.score,
                "IS_SELECTED": candidate.proxy_id == match_result.selected_proxy,
                "MATCHED_ATTRIBUTES": _join_list(candidate.matched_attributes),
                "MISSING_ATTRIBUTES": _join_list(candidate.missing_attributes),
                "CONFLICTING_ATTRIBUTES": _join_list(candidate.conflicting_attributes),
            }
        )

    if match_result.selected_proxy is not None and match_result.selected_proxy not in seen_proxy_ids:
        rows.append(
            {
                "ROENTRY_ID": roentry_id,
                "SOURCE_ROW_ID": match_result.row_id,
                "LINE_NO": len(rows) + 1,
                "CANDIDATE_PROXY_ID": match_result.selected_proxy,
                "CANDIDATE_RANK": None,
                "CANDIDATE_SCORE": match_result.confidence,
                "IS_SELECTED": True,
                "MATCHED_ATTRIBUTES": "",
                "MISSING_ATTRIBUTES": "",
                "CONFLICTING_ATTRIBUTES": "",
            }
        )

    return rows


@time_execution
@log_step
def build_ro_payload(
    final_matches: list[MatchResult | ReviewedMatch],
    source_rows: list[ParsedSourceRow],
    proxy_items: list[ProxyItem],
) -> dict[str, pd.DataFrame]:
    """Build local table-shaped RO payload dataframes without any DB writes."""
    source_lookup = {row.row_id: row for row in source_rows}
    proxy_lookup = {proxy.proxy_id: proxy for proxy in proxy_items}

    mst_rows: list[dict[str, object]] = []
    dtl_rows: list[dict[str, object]] = []
    sub_rows: list[dict[str, object]] = []

    for raw_match in final_matches:
        match_result = _coerce_reviewed_match(raw_match)
        if match_result.status != "matched" or match_result.selected_proxy is None:
            continue

        source_row = source_lookup.get(match_result.row_id)
        proxy_item = proxy_lookup.get(match_result.selected_proxy)
        if source_row is None or proxy_item is None:
            continue

        if source_row.period_amount_records:
            month_values = _month_values_from_period_records(source_row)
            adjusted_month_values = _adjusted_month_values_from_period_records(
                source_row,
                month_values,
            )
        else:
            month_values = _legacy_month_values(source_row)
            adjusted_month_values = _legacy_adjusted_month_values(source_row)

        roentry_id = _build_roentry_id(match_result.row_id)

        mst_rows.append(
            {
                "ROENTRY_ID": roentry_id,
                "SOURCE_ROW_ID": match_result.row_id,
                "MATCH_STATUS": match_result.status,
                "REVIEW_ACTION": match_result.review_action,
                "REVIEW_STATUS": match_result.review_status,
                "SELECTED_PROXY_ID": proxy_item.proxy_id,
                "PROXY_CODE": proxy_item.proxy_code,
                "PROG_ID": match_result.gen_id,
                "GEN_IDS": _join_int_list(match_result.gen_ids),
                "GEN_ID_STATUS": match_result.enrichment_status,
                "NDL_ID": match_result.ndl_id,
                "NDL_DESC": match_result.ndl_desc,
                "PRODCATG_ID": match_result.prodcatg_id,
                "MATCH_CONFIDENCE": match_result.confidence,
                "MATCH_REASON": match_result.reason,
                "REVIEW_NOTE": match_result.review_notes,
            }
        )

        dtl_rows.append(
            {
                "ROENTRY_ID": roentry_id,
                "SOURCE_ROW_ID": match_result.row_id,
                "RAW_DESCRIPTION": source_row.raw_description,
                "CANONICAL_DESCRIPTION": source_row.canonical_description,
                "PACK_SIZE": source_row.pack_size,
                "PAIR_PACK": source_row.pair_pack,
                **{
                    month_name: month_values.get(month_name)
                    for month_name in _MONTH_COLUMNS
                },
                **{
                    f"{month_name}_adj": adjusted_month_values.get(month_name)
                    for month_name in _MONTH_COLUMNS
                },
                "COLOR": source_row.color,
                "SEGMENT": source_row.segment,
                "LENGTH_CATEGORY": source_row.length_category,
                "FEATURES": _join_list(source_row.features),
                "SELECTED_PROXY_DESCRIPTION": proxy_item.description,
                "SELECTED_PROXY_CANONICAL_DESCRIPTION": proxy_item.canonical_description,
                "SELECTED_PROXY_PACK_SIZE": proxy_item.pack_size,
                "SELECTED_PROXY_COLOR": proxy_item.color,
                "SELECTED_PROXY_SEGMENT": proxy_item.segment,
                "SELECTED_PROXY_LENGTH_CATEGORY": proxy_item.length_category,
                "SELECTED_PROXY_FEATURES": _join_list(proxy_item.features),
                "MATCH_CONFIDENCE": match_result.confidence,
                "MATCH_REASON": match_result.reason,
            }
        )

        for candidate_row in _candidate_rows(match_result):
            proxy_item_candidate = proxy_lookup.get(int(candidate_row["CANDIDATE_PROXY_ID"]))
            sub_rows.append(
                {
                    **candidate_row,
                    "CANDIDATE_PROXY_CODE": proxy_item_candidate.proxy_code
                    if proxy_item_candidate is not None
                    else None,
                    "CANDIDATE_DESCRIPTION": proxy_item_candidate.description
                    if proxy_item_candidate is not None
                    else None,
                }
            )

    return {
        MST_SHEET: pd.DataFrame(mst_rows, columns=_MST_COLUMNS),
        DTL_SHEET: pd.DataFrame(dtl_rows, columns=_DTL_COLUMNS),
        SUB_SHEET: pd.DataFrame(sub_rows, columns=_SUB_COLUMNS),
    }


@time_execution
@log_step
def export_ro_payload(
    payload_dict: dict[str, pd.DataFrame],
    output_path: str | Path | BinaryIO | BytesIO,
) -> Path | None:
    """Export RO payload dataframes locally as a multi-sheet Excel workbook or CSV files."""
    if hasattr(output_path, "write"):
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            for sheet_name, frame in payload_dict.items():
                frame.to_excel(writer, sheet_name=sheet_name, index=False)
        if hasattr(output_path, "seek"):
            output_path.seek(0)
        return None

    export_path = Path(output_path)
    if export_path.suffix.lower() in {".xlsx", ".xlsm"} or not export_path.suffix:
        workbook_path = export_path if export_path.suffix else export_path.with_suffix(".xlsx")
        workbook_path.parent.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(workbook_path, engine="openpyxl") as writer:
            for sheet_name, frame in payload_dict.items():
                frame.to_excel(writer, sheet_name=sheet_name, index=False)
        return workbook_path

    export_path.mkdir(parents=True, exist_ok=True)
    for sheet_name, frame in payload_dict.items():
        frame.to_csv(export_path / f"{sheet_name}.csv", index=False)
    return export_path


@time_execution
@log_step
def build_ro_payloads(
    source_rows: list[ParsedSourceRow],
    match_results: list[MatchResult],
    proxy_items: list[ProxyItem],
) -> list[ROPayload]:
    """Compatibility wrapper that preserves the earlier structured payload list."""
    source_lookup = {row.row_id: row for row in source_rows}
    proxy_lookup = {proxy.proxy_id: proxy for proxy in proxy_items}
    payloads: list[ROPayload] = []

    for match_result in match_results:
        if match_result.status != "matched" or match_result.selected_proxy is None:
            continue

        source_row = source_lookup.get(match_result.row_id)
        proxy_item = proxy_lookup.get(match_result.selected_proxy)
        if source_row is None or proxy_item is None:
            continue

        selected_candidate = _selected_candidate(_coerce_reviewed_match(match_result))
        payloads.append(
            ROPayload(
                row_id=match_result.row_id,
                roentry_mst=ROEntryMstPayload(
                    row_id=match_result.row_id,
                    proxy_id=proxy_item.proxy_id,
                    proxy_code=proxy_item.proxy_code,
                    prog_id=match_result.gen_id,
                    gen_ids=list(match_result.gen_ids),
                    gen_id_status=match_result.enrichment_status,
                    ndl_id=match_result.ndl_id,
                    ndl_desc=match_result.ndl_desc,
                    prodcatg_id=match_result.prodcatg_id,
                    status=match_result.status,
                ),
                roentry_dtl=ROEntryDtlPayload(
                    row_id=match_result.row_id,
                    raw_description=source_row.raw_description,
                    canonical_description=source_row.canonical_description,
                    confidence=match_result.confidence,
                    reason=match_result.reason,
                ),
                roentry_sub=ROEntrySubPayload(
                    row_id=match_result.row_id,
                    selected_proxy=proxy_item.proxy_id,
                    top_candidate_proxy_ids=[
                        candidate.proxy_id for candidate in match_result.top_candidates
                    ],
                    matched_attributes=selected_candidate.matched_attributes
                    if selected_candidate is not None
                    else [],
                ),
            )
        )

    return payloads


def ro_payloads_to_frame(ro_payloads: list[ROPayload]) -> pd.DataFrame:
    """Serialize compatibility payloads into a dataframe placeholder."""
    return pd.DataFrame([ro_payload.model_dump(mode="json") for ro_payload in ro_payloads])
