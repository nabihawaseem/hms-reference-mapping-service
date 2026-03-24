from __future__ import annotations

from io import BytesIO
import sys
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from models.match_models import MatchCandidate, MatchResult, ReviewedMatch  # noqa: E402
from models.proxy_models import ProxyItem  # noqa: E402
from pipeline.ro_builder import build_ro_payload, export_ro_payload  # noqa: E402
from run_pipeline import PipelineRunResult, run, run_parse_only  # noqa: E402

_SESSION_RESULT_KEY = "pipeline_result"
_SESSION_FILENAME_KEY = "uploaded_filename"
_SESSION_REVIEWED_RESULTS_KEY = "reviewed_results"


def _initialize_session_state() -> None:
    st.session_state.setdefault(_SESSION_RESULT_KEY, None)
    st.session_state.setdefault(_SESSION_FILENAME_KEY, None)
    st.session_state.setdefault(_SESSION_REVIEWED_RESULTS_KEY, {})


def _get_pipeline_result() -> PipelineRunResult | None:
    result = st.session_state.get(_SESSION_RESULT_KEY)
    if isinstance(result, PipelineRunResult):
        return result
    return None


def _set_pipeline_result(result: PipelineRunResult, filename: str | None) -> None:
    st.session_state[_SESSION_RESULT_KEY] = result
    st.session_state[_SESSION_FILENAME_KEY] = filename
    st.session_state[_SESSION_REVIEWED_RESULTS_KEY] = _build_default_reviewed_results(result)


def _build_default_reviewed_results(result: PipelineRunResult) -> dict[str, ReviewedMatch]:
    reviewed_results: dict[str, ReviewedMatch] = {}
    for match_result in result.match_results:
        if match_result.status != "matched" or match_result.selected_proxy is None:
            continue
        reviewed_results[match_result.row_id] = ReviewedMatch(
            row_id=match_result.row_id,
            status="matched",
            selected_proxy=match_result.selected_proxy,
            confidence=match_result.confidence,
            reason=match_result.reason,
            top_candidates=match_result.top_candidates,
            original_status=match_result.status,
            review_action="system",
            review_status="system",
            review_notes=None,
        )
    return reviewed_results


def _get_reviewed_results() -> dict[str, ReviewedMatch]:
    reviewed_results = st.session_state.get(_SESSION_REVIEWED_RESULTS_KEY, {})
    if not isinstance(reviewed_results, dict):
        return {}
    return {
        row_id: review
        for row_id, review in reviewed_results.items()
        if isinstance(review, ReviewedMatch)
    }


def _set_reviewed_results(reviewed_results: dict[str, ReviewedMatch]) -> None:
    st.session_state[_SESSION_REVIEWED_RESULTS_KEY] = reviewed_results


def _summary_metrics(result: PipelineRunResult) -> None:
    summary = result.summary
    metric_columns = st.columns(5)
    metric_columns[0].metric("Source Rows", summary.source_rows)
    metric_columns[1].metric("Proxy Items", summary.proxy_items)
    metric_columns[2].metric("Matched", summary.matched_rows)
    metric_columns[3].metric("Exceptions", summary.exception_rows)
    metric_columns[4].metric("RO Payloads", summary.ro_payloads)


def _result_to_frame(items: list[object]) -> pd.DataFrame:
    if not items:
        return pd.DataFrame()
    return pd.DataFrame([item.model_dump(mode="json") for item in items])


def _format_list_value(value: object) -> object:
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return value


def _period_column_label(period_name: str, start_date: str | None, end_date: str | None) -> str:
    if start_date and end_date:
        return f"{period_name} | {start_date} to {end_date}"
    return period_name


def _parsed_data_wide_frame(result: PipelineRunResult) -> tuple[pd.DataFrame, list[str]]:
    if not result.source_rows:
        return pd.DataFrame(), []

    source_document = result.source_document
    ordered_periods = source_document.period_columns if source_document is not None else []
    period_label_map = {
        period_column.name: _period_column_label(
            period_column.name,
            period_column.start_date,
            period_column.end_date,
        )
        for period_column in ordered_periods
    }
    period_display_columns = [period_label_map[period_column.name] for period_column in ordered_periods]

    rows: list[dict[str, object]] = []
    for source_row in result.source_rows:
        row_data = source_row.model_dump(mode="json")
        row_data.pop("period_amounts", None)
        row_data.pop("period_amount_records", None)
        for key, value in list(row_data.items()):
            row_data[key] = _format_list_value(value)

        for period_column in ordered_periods:
            row_data[period_label_map[period_column.name]] = None

        for period_record in source_row.period_amount_records:
            display_label = period_label_map.get(
                period_record.period_id,
                _period_column_label(
                    period_record.period_id,
                    period_record.start_date,
                    period_record.end_date,
                ),
            )
            row_data[display_label] = period_record.amount

        rows.append(row_data)

    if source_document is not None and source_document.grand_total:
        grand_total_row = {column: None for column in rows[0].keys()}
        grand_total_row["row_id"] = "grand-total"
        grand_total_row["raw_description"] = "Grand Total"
        if "validation_flags" in grand_total_row:
            grand_total_row["validation_flags"] = ", ".join(
                source_document.document_validation.validation_flags
            )
        for period_column in ordered_periods:
            display_label = period_label_map[period_column.name]
            grand_total_row[display_label] = source_document.grand_total.get(period_column.name)
        if "row_total" in grand_total_row:
            grand_total_row["row_total"] = source_document.grand_total.get("Total")
        rows.append(grand_total_row)

    display_frame = pd.DataFrame(rows)
    numeric_columns = [
        *period_display_columns,
        *[
            column
            for column in ("row_total", "source_y", "source_top", "source_bottom")
            if column in display_frame.columns
        ],
    ]
    for column in numeric_columns:
        display_frame[column] = pd.to_numeric(display_frame[column], errors="coerce")

    left_priority_columns = [
        "row_id",
        "dept_id",
        "raw_description",
        "canonical_description",
        "pack_size",
        "color",
        "segment",
        "length_category",
        "features",
    ]
    leading_columns = [
        column for column in left_priority_columns if column in display_frame.columns
    ]
    trailing_columns = [
        column
        for column in display_frame.columns
        if column not in leading_columns and column not in period_display_columns and column != "row_total"
    ]
    ordered_columns = leading_columns + period_display_columns
    if "row_total" in display_frame.columns:
        ordered_columns.append("row_total")
    ordered_columns.extend(trailing_columns)

    return display_frame.loc[:, ordered_columns], period_display_columns


def _parsed_data_column_config(
    frame: pd.DataFrame,
    period_display_columns: list[str],
) -> dict[str, object]:
    column_config: dict[str, object] = {}
    for column in period_display_columns:
        column_config[column] = st.column_config.NumberColumn(column, format="%,d")

    if "row_total" in frame.columns:
        column_config["row_total"] = st.column_config.NumberColumn("row_total", format="%,d")
    for float_column in ("source_y", "source_top", "source_bottom"):
        if float_column in frame.columns:
            column_config[float_column] = st.column_config.NumberColumn(
                float_column,
                format="%.2f",
            )
    return column_config


def _matching_candidates_frame(
    result: PipelineRunResult,
    reviewed_results: dict[str, ReviewedMatch],
) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for match_result in result.match_results:
        reviewed_match = reviewed_results.get(match_result.row_id)
        for candidate in match_result.top_candidates:
            rows.append(
                {
                    "row_id": match_result.row_id,
                    "status": match_result.status,
                    "selected_proxy": match_result.selected_proxy,
                    "final_selected_proxy": reviewed_match.selected_proxy
                    if reviewed_match is not None
                    else match_result.selected_proxy,
                    "review_action": reviewed_match.review_action
                    if reviewed_match is not None
                    else "pending",
                    "review_status": reviewed_match.review_status
                    if reviewed_match is not None
                    else "pending",
                    "confidence": match_result.confidence,
                    "reason": match_result.reason,
                    "candidate_proxy_id": candidate.proxy_id,
                    "rank": candidate.rank,
                    "score": candidate.score,
                    "matched_attributes": ", ".join(candidate.matched_attributes),
                    "missing_attributes": ", ".join(candidate.missing_attributes),
                    "conflicting_attributes": ", ".join(candidate.conflicting_attributes),
                }
            )
    return pd.DataFrame(rows)


def _render_pipeline_status(result: PipelineRunResult) -> None:
    if result.errors:
        st.error("Pipeline completed with errors.")
        st.json([error.model_dump(mode="json") for error in result.errors])
    elif result.run_mode == "parse_only":
        st.success("Parsing completed successfully.")
    else:
        st.success("Pipeline executed successfully.")


def _get_match_result(result: PipelineRunResult, row_id: str) -> MatchResult | None:
    return next((match for match in result.match_results if match.row_id == row_id), None)


def _proxy_lookup(result: PipelineRunResult) -> dict[int, ProxyItem]:
    return {proxy.proxy_id: proxy for proxy in result.proxy_items}


def _proxy_label(proxy_item: ProxyItem) -> str:
    return f"{proxy_item.proxy_id} | {proxy_item.proxy_code} | {proxy_item.canonical_description}"


def _candidate_label(candidate: MatchCandidate, proxy_lookup: dict[int, ProxyItem]) -> str:
    proxy_item = proxy_lookup.get(candidate.proxy_id)
    description = proxy_item.canonical_description if proxy_item is not None else "Unknown proxy"
    return f"{candidate.proxy_id} | rank {candidate.rank} | score {candidate.score:.4f} | {description}"


def _build_reviewed_match(
    match_result: MatchResult,
    selected_proxy: int,
    review_action: str,
    review_status: str,
    review_notes: str | None,
) -> ReviewedMatch:
    selected_candidate = next(
        (
            candidate
            for candidate in match_result.top_candidates
            if candidate.proxy_id == selected_proxy
        ),
        None,
    )
    confidence = selected_candidate.score if selected_candidate is not None else 1.0
    reason = (
        f"{match_result.reason} Reviewed in Streamlit as {review_action}."
        if match_result.reason
        else f"Reviewed in Streamlit as {review_action}."
    )
    return ReviewedMatch(
        row_id=match_result.row_id,
        status="matched",
        selected_proxy=selected_proxy,
        confidence=confidence,
        reason=reason,
        top_candidates=match_result.top_candidates,
        original_status=match_result.status,
        review_action=review_action,
        review_status=review_status,
        review_notes=review_notes or None,
    )


def _reviewed_exception_count(result: PipelineRunResult, reviewed_results: dict[str, ReviewedMatch]) -> int:
    exception_row_ids = {exception_row.row_id for exception_row in result.exception_rows}
    return sum(
        row_id in exception_row_ids and reviewed.review_action != "system"
        for row_id, reviewed in reviewed_results.items()
    )


def _get_final_matches(result: PipelineRunResult) -> list[ReviewedMatch]:
    reviewed_results = _get_reviewed_results()
    final_matches = sorted(reviewed_results.values(), key=lambda reviewed: reviewed.row_id)
    return [
        reviewed_match
        for reviewed_match in final_matches
        if reviewed_match.status == "matched" and reviewed_match.selected_proxy is not None
    ]


def _run_pipeline_from_upload(uploaded_file: st.runtime.uploaded_file_manager.UploadedFile) -> None:
    suffix = Path(uploaded_file.name).suffix or ".pdf"
    temp_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(uploaded_file.getbuffer())
            temp_path = Path(temp_file.name)

        result = run(temp_path)
        _set_pipeline_result(result, uploaded_file.name)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def _run_parse_only_from_upload(uploaded_file: st.runtime.uploaded_file_manager.UploadedFile) -> None:
    suffix = Path(uploaded_file.name).suffix or ".pdf"
    temp_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(uploaded_file.getbuffer())
            temp_path = Path(temp_file.name)

        result = run_parse_only(temp_path)
        _set_pipeline_result(result, uploaded_file.name)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def _render_upload_page() -> None:
    st.subheader("Upload Page")
    st.write("Upload a PDF, inspect the parsed rows first, or run the full mapping pipeline.")

    uploaded_file = st.file_uploader("Upload PDF", type=["pdf"])
    button_columns = st.columns(2)
    parse_only_clicked = button_columns[0].button("Parse Only", type="primary", width="stretch")
    run_clicked = button_columns[1].button("Run Full Pipeline", width="stretch")

    if parse_only_clicked or run_clicked:
        if uploaded_file is None:
            st.warning("Upload a PDF before running the pipeline.")
            return

        if parse_only_clicked:
            with st.spinner("Parsing uploaded PDF..."):
                _run_parse_only_from_upload(uploaded_file)
        else:
            with st.spinner("Running pipeline..."):
                _run_pipeline_from_upload(uploaded_file)

    result = _get_pipeline_result()
    if result is None:
        st.info("No pipeline result is stored in this session yet.")
        return

    st.divider()
    filename = st.session_state.get(_SESSION_FILENAME_KEY)
    if filename:
        st.caption(f"Latest upload: {filename}")
    if result.run_mode == "parse_only":
        st.caption("Latest run mode: parse only")
    else:
        st.caption("Latest run mode: full pipeline")
    _summary_metrics(result)
    _render_pipeline_status(result)


def _render_parsed_data_page(result: PipelineRunResult | None) -> None:
    st.subheader("Parsed Data Page")
    if result is None:
        st.info("Run the pipeline from the Upload Page to view parsed rows.")
        return

    parsed_frame, period_display_columns = _parsed_data_wide_frame(result)
    if parsed_frame.empty:
        st.info("No parsed rows are available.")
        return

    st.dataframe(
        parsed_frame,
        width="stretch",
        hide_index=True,
        column_config=_parsed_data_column_config(parsed_frame, period_display_columns),
    )


def _render_matching_results_page(result: PipelineRunResult | None) -> None:
    st.subheader("Matching Results Page")
    if result is None:
        st.info("Run the pipeline from the Upload Page to view matching results.")
        return
    if result.run_mode == "parse_only":
        st.info("This result was generated with Parse Only. Run the full pipeline to view matching results.")
        return

    reviewed_results = _get_reviewed_results()
    results_frame = _result_to_frame(result.match_results)
    candidates_frame = _matching_candidates_frame(result, reviewed_results)

    if results_frame.empty:
        st.info("No match results are available.")
        return

    st.markdown("**Match Summary**")
    st.dataframe(results_frame, width="stretch", hide_index=True)

    st.markdown("**Top Candidates**")
    if candidates_frame.empty:
        st.info("No candidates were produced.")
    else:
        st.dataframe(candidates_frame, width="stretch", hide_index=True)


def _render_exception_page(result: PipelineRunResult | None) -> None:
    st.subheader("Exception Page")
    if result is None:
        st.info("Run the pipeline from the Upload Page to view exception rows.")
        return
    if result.run_mode == "parse_only":
        st.info("This result was generated with Parse Only. Run the full pipeline to review exceptions.")
        return

    reviewed_results = _get_reviewed_results()
    reviewed_count = _reviewed_exception_count(result, reviewed_results)
    pending_count = max(len(result.exception_rows) - reviewed_count, 0)
    summary_columns = st.columns(2)
    summary_columns[0].metric("Reviewed Exceptions", reviewed_count)
    summary_columns[1].metric("Pending Exceptions", pending_count)

    exception_frame = _result_to_frame(result.exception_rows)
    if exception_frame.empty:
        st.success("No rows currently require review.")
        return

    proxy_lookup = _proxy_lookup(result)
    proxy_ids = list(proxy_lookup.keys())

    for exception_row in result.exception_rows:
        match_result = _get_match_result(result, exception_row.row_id)
        current_review = reviewed_results.get(exception_row.row_id)
        expander_label = f"{exception_row.row_id} | {exception_row.description}"

        with st.expander(expander_label, expanded=current_review is None):
            st.write(exception_row.reason)

            if current_review is not None and current_review.review_action != "system":
                st.success(
                    f"Stored review: {current_review.review_status} "
                    f"for proxy {current_review.selected_proxy}"
                )
                if current_review.review_notes:
                    st.caption(f"Notes: {current_review.review_notes}")

            if match_result is None:
                st.warning("No match result found for this row.")
                continue

            st.markdown("**Top Candidates**")
            if match_result.top_candidates:
                candidate_frame = pd.DataFrame(
                    [
                        {
                            "proxy_id": candidate.proxy_id,
                            "rank": candidate.rank,
                            "score": candidate.score,
                            "matched_attributes": ", ".join(candidate.matched_attributes),
                            "missing_attributes": ", ".join(candidate.missing_attributes),
                            "conflicting_attributes": ", ".join(candidate.conflicting_attributes),
                        }
                        for candidate in match_result.top_candidates
                    ]
                )
                st.dataframe(candidate_frame, width="stretch", hide_index=True)
            else:
                st.info("No top candidates were generated. Use override to choose any proxy item.")

            candidate_ids = [candidate.proxy_id for candidate in match_result.top_candidates]
            default_candidate_proxy = None
            if current_review is not None and current_review.selected_proxy in candidate_ids:
                default_candidate_proxy = current_review.selected_proxy
            elif match_result.selected_proxy in candidate_ids:
                default_candidate_proxy = match_result.selected_proxy
            elif candidate_ids:
                default_candidate_proxy = candidate_ids[0]

            if candidate_ids:
                candidate_index = candidate_ids.index(default_candidate_proxy)
                selected_candidate_proxy = st.selectbox(
                    "Select correct proxy candidate",
                    options=candidate_ids,
                    index=candidate_index,
                    format_func=lambda proxy_id: _candidate_label(
                        next(
                            candidate
                            for candidate in match_result.top_candidates
                            if candidate.proxy_id == proxy_id
                        ),
                        proxy_lookup,
                    ),
                    key=f"candidate_{exception_row.row_id}",
                )
            else:
                selected_candidate_proxy = None

            override_options = [None, *proxy_ids]
            default_override_proxy = None
            if current_review is not None and current_review.review_action == "override":
                default_override_proxy = current_review.selected_proxy
            override_index = override_options.index(default_override_proxy)
            selected_override_proxy = st.selectbox(
                "Override result with proxy item",
                options=override_options,
                index=override_index,
                format_func=lambda proxy_id: "No override selected"
                if proxy_id is None
                else _proxy_label(proxy_lookup[proxy_id]),
                key=f"override_{exception_row.row_id}",
            )

            review_notes = st.text_area(
                "Review notes",
                value=current_review.review_notes if current_review is not None else "",
                key=f"notes_{exception_row.row_id}",
            )

            action_columns = st.columns(3)
            if action_columns[0].button("Approve Mapping", key=f"approve_{exception_row.row_id}"):
                if selected_candidate_proxy is None:
                    st.warning("Select a candidate before approving the mapping.")
                else:
                    reviewed_results[exception_row.row_id] = _build_reviewed_match(
                        match_result=match_result,
                        selected_proxy=selected_candidate_proxy,
                        review_action="approve",
                        review_status="approved",
                        review_notes=review_notes,
                    )
                    _set_reviewed_results(reviewed_results)
                    st.rerun()

            if action_columns[1].button("Override Result", key=f"save_override_{exception_row.row_id}"):
                if selected_override_proxy is None:
                    st.warning("Choose a proxy item to override the current result.")
                else:
                    reviewed_results[exception_row.row_id] = _build_reviewed_match(
                        match_result=match_result,
                        selected_proxy=selected_override_proxy,
                        review_action="override",
                        review_status="overridden",
                        review_notes=review_notes,
                    )
                    _set_reviewed_results(reviewed_results)
                    st.rerun()

            if action_columns[2].button("Clear Review", key=f"clear_{exception_row.row_id}"):
                reviewed_results.pop(exception_row.row_id, None)
                _set_reviewed_results(reviewed_results)
                st.rerun()


def _render_ro_payload_page(result: PipelineRunResult | None) -> None:
    st.subheader("RO Payload Page")
    if result is None:
        st.info("Run the pipeline from the Upload Page to view payload previews.")
        return
    if result.run_mode == "parse_only":
        st.info("This result was generated with Parse Only. Run the full pipeline to build RO payloads.")
        return

    final_matches = _get_final_matches(result)
    if not final_matches:
        st.info("No approved or overridden final matches are available for payload generation.")
        return

    payload_dict = build_ro_payload(final_matches, result.source_rows, result.proxy_items)
    payload_counts = {
        table_name: len(frame.index)
        for table_name, frame in payload_dict.items()
    }
    st.json(payload_counts)

    unresolved_exceptions = len(result.exception_rows) - _reviewed_exception_count(
        result,
        _get_reviewed_results(),
    )
    if unresolved_exceptions > 0:
        st.warning(
            f"{unresolved_exceptions} exception row(s) are still unresolved and are excluded "
            "from the payload export."
        )

    tabs = st.tabs(list(payload_dict.keys()))
    for tab, (table_name, frame) in zip(tabs, payload_dict.items()):
        with tab:
            if frame.empty:
                st.info(f"No rows for {table_name}.")
            else:
                st.dataframe(frame, width="stretch", hide_index=True)

    output_buffer = BytesIO()
    export_ro_payload(payload_dict, output_buffer)
    download_name = "ro_payload_export.xlsx"
    filename = st.session_state.get(_SESSION_FILENAME_KEY)
    if filename:
        download_name = f"{Path(filename).stem}_ro_payload.xlsx"

    st.download_button(
        "Download Excel Payload",
        data=output_buffer.getvalue(),
        file_name=download_name,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        width="stretch",
    )


def main() -> None:
    st.set_page_config(page_title="Proxy Mapping Pipeline", layout="wide")
    _initialize_session_state()

    st.title("Proxy Mapping Pipeline")
    st.caption("Upload a PDF, run the pipeline, and inspect parsed rows, matches, exceptions, and RO payloads.")

    page = st.sidebar.radio(
        "Pages",
        (
            "Upload Page",
            "Parsed Data Page",
            "Matching Results Page",
            "Exception Page",
            "RO Payload Page",
        ),
    )

    result = _get_pipeline_result()
    if result is not None:
        st.sidebar.caption("Latest pipeline run")
        st.sidebar.json(result.summary.model_dump(mode="json"))

    if page == "Upload Page":
        _render_upload_page()
    elif page == "Parsed Data Page":
        _render_parsed_data_page(result)
    elif page == "Matching Results Page":
        _render_matching_results_page(result)
    elif page == "Exception Page":
        _render_exception_page(result)
    else:
        _render_ro_payload_page(result)


if __name__ == "__main__":
    main()
