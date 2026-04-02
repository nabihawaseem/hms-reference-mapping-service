from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from utils.logger import get_logger

logger = get_logger(__name__)
_THICK_MODE_INITIALIZED = False
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_DOTENV_PATH = _PROJECT_ROOT / ".env"


def _is_truthy(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().strip("\"'").lower() in {"1", "true", "yes", "on"}


def _clean_env(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().strip("\"'")
    return cleaned or None


def _build_dsn(oracledb_module: Any) -> str | None:
    dsn = _clean_env(os.getenv("ORACLE_DSN"))
    if dsn:
        return dsn

    host = _clean_env(os.getenv("ORACLE_HOST"))
    port = _clean_env(os.getenv("ORACLE_PORT")) or "1521"
    service_name = _clean_env(os.getenv("ORACLE_SERVICE"))
    sid = _clean_env(os.getenv("ORACLE_SID"))

    if host and service_name:
        return oracledb_module.makedsn(host=host, port=int(port), service_name=service_name)
    if host and sid:
        return oracledb_module.makedsn(host=host, port=int(port), sid=sid)

    return None


def _initialize_thick_mode(oracledb_module: Any) -> None:
    global _THICK_MODE_INITIALIZED

    if _THICK_MODE_INITIALIZED:
        return
    if not _is_truthy(os.getenv("PYTHON_ORACLEDB_USE_THICK")):
        return

    client_lib_dir = _clean_env(os.getenv("ORACLE_CLIENT_LIB_DIR"))
    if not client_lib_dir:
        logger.warning(
            "PYTHON_ORACLEDB_USE_THICK is enabled but ORACLE_CLIENT_LIB_DIR is not set."
        )
        return

    client_path = Path(client_lib_dir)
    if not client_path.exists():
        logger.warning("Oracle client library directory does not exist: %s", client_path)
        return

    try:
        oracledb_module.init_oracle_client(lib_dir=str(client_path))
        _THICK_MODE_INITIALIZED = True
    except Exception as exc:
        logger.warning("Failed to initialize Oracle thick mode: %s", exc)


def get_connection() -> Any | None:
    """Return an Oracle connection when environment variables are configured."""
    # Load project-level .env deterministically (independent of process CWD).
    load_dotenv(dotenv_path=_DOTENV_PATH)

    try:
        import oracledb
    except ModuleNotFoundError:
        logger.warning("oracledb is not installed; Oracle connection is unavailable.")
        return None

    _initialize_thick_mode(oracledb)

    user = _clean_env(os.getenv("ORACLE_USER"))
    password = _clean_env(os.getenv("ORACLE_PASSWORD"))
    dsn = _build_dsn(oracledb)

    if not all((user, password, dsn)):
        logger.warning(
            "Oracle connection settings are incomplete. Expected ORACLE_USER, "
            "ORACLE_PASSWORD, and either ORACLE_DSN or ORACLE_HOST with ORACLE_SERVICE/ORACLE_SID."
        )
        return None

    return oracledb.connect(user=user, password=password, dsn=dsn)
