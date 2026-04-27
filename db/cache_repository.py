from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from customer_scope import CUSTOMER_ID
from utils.logger import get_logger

logger = get_logger(__name__)
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_DOTENV_PATH = _PROJECT_ROOT / ".env"
_CUSTOMER_COLUMN_CANDIDATES = ("CUST_ID", "CUSTOMER_ID")
_FETCH_CACHE_SQL_UNSCOPED = """
SELECT
    pdf_description,
    hms_description,
    proxy_code
FROM public.primark_proxy
"""
_FETCH_CACHE_SQL_TEMPLATE = """
SELECT
    pdf_description,
    hms_description,
    proxy_code
FROM public.primark_proxy
WHERE {customer_column} = %(cust_id)s
"""


def _clean_env(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().strip("\"'")
    return cleaned or None


def _load_connection_settings() -> dict[str, Any] | None:
    # Load project-level .env deterministically (independent of process CWD).
    load_dotenv(dotenv_path=_DOTENV_PATH)

    host = _clean_env(os.getenv("POSTGRES_HOST"))
    port_value = _clean_env(os.getenv("POSTGRES_PORT")) or "5432"
    database = _clean_env(os.getenv("POSTGRES_DB"))
    user = _clean_env(os.getenv("POSTGRES_USER"))
    password = _clean_env(os.getenv("POSTGRES_PASSWORD"))

    if not all((host, port_value, database, user, password)):
        logger.warning(
            "PostgreSQL cache settings are incomplete. Expected POSTGRES_HOST, "
            "POSTGRES_PORT, POSTGRES_DB, POSTGRES_USER, and POSTGRES_PASSWORD."
        )
        return None

    try:
        port = int(port_value)
    except ValueError:
        logger.warning("POSTGRES_PORT must be an integer; received '%s'.", port_value)
        return None

    return {
        "host": host,
        "port": port,
        "database": database,
        "user": user,
        "password": password,
        "connect_timeout": 3,
    }


def fetch_all_cached_mappings() -> list[dict[str, Any]]:
    settings = _load_connection_settings()
    if settings is None:
        return []

    try:
        import psycopg2
    except ModuleNotFoundError:
        logger.warning("psycopg2 is not installed; PostgreSQL cache load is unavailable.")
        return []

    connection: Any | None = None
    try:
        connection = psycopg2.connect(**settings)
        cursor = connection.cursor()
        try:
            cursor.execute(
                """
SELECT column_name
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'primark_proxy'
"""
            )
            available_columns = {
                str(row[0]).strip().upper()
                for row in cursor.fetchall()
                if row and row[0] is not None
            }
            customer_column = next(
                (
                    candidate
                    for candidate in _CUSTOMER_COLUMN_CANDIDATES
                    if candidate in available_columns
                ),
                None,
            )
            if customer_column is None:
                logger.warning(
                    "public.primark_proxy has no customer-id column among %s; "
                    "relying on table-level Primark scoping.",
                    _CUSTOMER_COLUMN_CANDIDATES,
                )
                cursor.execute(_FETCH_CACHE_SQL_UNSCOPED)
            else:
                fetch_sql = _FETCH_CACHE_SQL_TEMPLATE.format(customer_column=customer_column)
                cursor.execute(fetch_sql, {"cust_id": CUSTOMER_ID})
            rows = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        if connection is not None:
            connection.close()

    return [
        {
            "pdf_description": row[0],
            "hms_description": row[1],
            "proxy_code": row[2],
        }
        for row in rows
    ]
