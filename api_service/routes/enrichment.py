from __future__ import annotations

import io

import pandas as pd
from fastapi import APIRouter, File, HTTPException, UploadFile

from proxy_enrichment.enrichment import enrich_dataframe

router = APIRouter(tags=["enrichment"])


def _json_safe_value(value: object) -> object:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


def _dataframe_to_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    raw_rows = df.to_dict(orient="records")
    return [
        {
            str(column_name): _json_safe_value(cell_value)
            for column_name, cell_value in row.items()
        }
        for row in raw_rows
    ]


@router.post("/enrich-csv")
async def enrich_csv(file: UploadFile = File(...)) -> dict[str, object]:
    filename = file.filename or ""
    if not filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files allowed")

    try:
        contents = await file.read()
        df = pd.read_csv(io.BytesIO(contents))
        enriched_df = enrich_dataframe(df)

        return {
            "status": "success",
            "input_rows": len(df),
            "output_rows": len(enriched_df),
            "skip_summary": enriched_df.attrs.get("skip_reason_counts", {}),
            "columns": [str(column) for column in enriched_df.columns],
            "rows": _dataframe_to_rows(enriched_df),
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
