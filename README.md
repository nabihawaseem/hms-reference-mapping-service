# Proxy Mapping Pipeline

Python pipeline for mapping style rows from a source PDF to proxy items loaded from Oracle, with deterministic matching, review handling, and local RO payload export.

## What the code does

- Parses page 2 of the uploaded PDF using a dynamic word-layout parser (`pdfplumber`).
- Cleans and normalizes style descriptions into structured merch attributes.
- Loads proxy master/detail rows from Oracle and parses proxy descriptions with the same rules.
- Matches source rows with a stage-based deterministic matcher:
  - cache match (`data/mapped_data.json`)
  - exact canonical match
  - direct scored match
  - family retrieval + scored match
  - review fallback
- Enriches matched rows with downstream plan attributes (`GEN_ID`, `NDL_ID`, `PRODCATG_ID`) via Oracle joins.
- Produces exception rows for review and supports two export paths in Streamlit:
  - consolidated approved mappings in one Excel sheet
  - RO payload tables (MST/DTL/SUB) for Excel or CSV export.

## Main entrypoints

- Backend full run: `run_pipeline.run(file_path)`
- Backend parse-only run: `run_pipeline.run_parse_only(file_path)`
- Frontend UI: `app/streamlit_app.py`
  - Upload page supports `Single PDF` and `Multiple PDFs` processing modes

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run_pipeline.py
streamlit run app/streamlit_app.py
```

## Oracle configuration

`db/oracle_connection.py` reads environment variables (via `.env` + process env):

- `ORACLE_USER`
- `ORACLE_PASSWORD`
- Either:
  - `ORACLE_DSN`
  - or `ORACLE_HOST` + (`ORACLE_SERVICE` or `ORACLE_SID`) and optional `ORACLE_PORT`

Optional thick mode:

- `PYTHON_ORACLEDB_USE_THICK=true`
- `ORACLE_CLIENT_LIB_DIR=<instant_client_path>`

If Oracle config is missing, proxy loading returns an empty list and matching can only use the local cache path.

## Useful commands

- Run tests:
  - `python -m unittest`
- Run one module:
  - `python -m unittest tests.test_pdf_layout_parser`

## Docs map

- [docs/architecture.md](docs/architecture.md)
- [docs/project_structure.md](docs/project_structure.md)
- [docs/pipeline_flow.md](docs/pipeline_flow.md)
- [docs/parsing_logic.md](docs/parsing_logic.md)
- [docs/matching_logic.md](docs/matching_logic.md)
- [docs/exception_workflow.md](docs/exception_workflow.md)
- [docs/ro_payload.md](docs/ro_payload.md)
- [docs/decisions_and_tradeoffs.md](docs/decisions_and_tradeoffs.md)
