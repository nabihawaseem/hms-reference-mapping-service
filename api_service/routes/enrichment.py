from __future__ import annotations

import os
import tempfile

import pandas as pd
from fastapi import APIRouter, File, HTTPException, UploadFile

from proxy_enrichment.enrichment import enrich_dataframe

router = APIRouter(tags=["enrichment"])


@router.post("/enrich-csv")
async def enrich_csv(file: UploadFile = File(...)) -> dict[str, object]:
    filename = file.filename or ""
    if not filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files allowed")

    input_path: str | None = None
    output_path: str | None = None
    try:
        contents = await file.read()

        with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
            tmp.write(contents)
            input_path = tmp.name

        df = pd.read_csv(input_path)
        enriched_df = enrich_dataframe(df)

        output_path = input_path.replace(".csv", "_enriched.csv")
        enriched_df.to_csv(output_path, index=False)

        return {
            "status": "success",
            "input_rows": len(df),
            "output_rows": len(enriched_df),
            "skip_summary": enriched_df.attrs.get("skip_reason_counts", {}),
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        for path in (input_path, output_path):
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
