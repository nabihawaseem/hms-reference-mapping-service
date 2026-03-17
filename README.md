# Proxy Mapping Project

Minimal Python 3.11 scaffold for a proxy mapping pipeline with a Streamlit entrypoint.

## Included components

- `app/streamlit_app.py`: placeholder UI for running the pipeline
- `pipeline/`: ingest, parse, matching, rerank, exception, and review object stubs
- `models/`: pydantic data models
- `config/`: starter JSON configuration files
- `db/oracle_connection.py`: environment-driven Oracle connection helper
- `utils/`: logging and timing helpers

## Quick start

```bash
python -m venv .venv
.venv\\Scripts\\activate
pip install -r requirements.txt
python run_pipeline.py
streamlit run app/streamlit_app.py
```
