from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from api_service.main import app
from api_service.routes import enrichment as enrichment_route

client = TestClient(app)


def test_enrich_csv_rejects_non_csv_upload() -> None:
    response = client.post(
        "/enrich-csv",
        files={"file": ("sample.txt", b"not,csv", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Only CSV files allowed"}


def test_enrich_csv_returns_enriched_rows_payload(monkeypatch) -> None:
    def _fake_enrich_dataframe(df: pd.DataFrame) -> pd.DataFrame:
        enriched_df = df.copy()
        enriched_df["il_reference"] = "IL-100"
        enriched_df["ps_code"] = "PS-100"
        enriched_df["mapping_status"] = "IL_AND_PS_MAPPED"
        enriched_df.attrs["skip_reason_counts"] = {"proxy_not_found": 1}
        return enriched_df

    monkeypatch.setattr(enrichment_route, "enrich_dataframe", _fake_enrich_dataframe)

    csv_payload = b"proxy,qty,wc_date\n3732,10,2026-06-21\n"
    response = client.post(
        "/enrich-csv",
        files={"file": ("sample.csv", csv_payload, "text/csv")},
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "input_rows": 1,
        "output_rows": 1,
        "skip_summary": {"proxy_not_found": 1},
        "columns": ["proxy", "qty", "wc_date", "il_reference", "ps_code", "mapping_status"],
        "rows": [
            {
                "proxy": 3732,
                "qty": 10,
                "wc_date": "2026-06-21",
                "il_reference": "IL-100",
                "ps_code": "PS-100",
                "mapping_status": "IL_AND_PS_MAPPED",
            }
        ],
    }
