from __future__ import annotations

from pathlib import Path
import sys

import pandas as pd
import streamlit as st

# Ensure package imports work when running:
# `streamlit run proxy_enrichment/streamlit_enrichment_app.py`
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from proxy_enrichment.enrichment import enrich_dataframe

_SAMPLE_INPUT_PATH = Path("input") / "TRO-MRP" / "Proxy-approved-rows(in).csv"


def _to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


def main() -> None:
    st.set_page_config(page_title="CSV Enrichment", layout="wide")
    st.title("Proxy CSV Enrichment")
    st.caption("CSV file -> Enriched CSV via Oracle DB queries only (no API/pipeline dependency).")
    st.caption(f"Sample file in repo: `{_SAMPLE_INPUT_PATH}`")

    uploaded_file = st.file_uploader("Upload approved CSV file", type=["csv"])
    if uploaded_file is None:
        st.info("Upload a CSV to start enrichment.")
        return

    try:
        input_df = pd.read_csv(uploaded_file)
    except Exception as exc:
        st.error(f"Failed to read CSV: {exc}")
        return

    st.subheader("Input DataFrame")
    st.dataframe(input_df, use_container_width=True, height=320)

    if not st.button("Run enrichment", type="primary"):
        return

    with st.spinner("Running enrichment against Oracle..."):
        try:
            output_df = enrich_dataframe(input_df)
        except Exception as exc:
            st.error(f"Enrichment failed: {exc}")
            return

    skipped_rows = output_df.attrs.get("skipped_rows", [])
    skipped_input_rows = int(output_df.attrs.get("skipped_input_rows", 0))

    metric_1, metric_2, metric_3 = st.columns(3)
    metric_1.metric("input row count", len(input_df))
    metric_2.metric("output row count", len(output_df))
    metric_3.metric("skipped rows", len(skipped_rows))
    st.caption(f"Input rows with zero output rows: {skipped_input_rows}")

    st.subheader("Output DataFrame")
    st.dataframe(output_df, use_container_width=True, height=360)

    if skipped_rows:
        st.subheader("Skipped Rows Log")
        st.dataframe(pd.DataFrame(skipped_rows), use_container_width=True, height=260)

    st.download_button(
        label="Download enriched CSV",
        data=_to_csv_bytes(output_df),
        file_name="enriched_output.csv",
        mime="text/csv",
    )


if __name__ == "__main__":
    main()
