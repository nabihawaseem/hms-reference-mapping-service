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


def get_connection_diagnostics() -> dict[str, Any]:
    """Return sanitized Oracle configuration diagnostics for logging/debugging."""
    load_dotenv(dotenv_path=_DOTENV_PATH)

    client_lib_dir = _clean_env(os.getenv("ORACLE_CLIENT_LIB_DIR"))
    thick_mode_requested = _is_truthy(os.getenv("PYTHON_ORACLEDB_USE_THICK"))
    diagnostics: dict[str, Any] = {
        "dotenv_path": str(_DOTENV_PATH),
        "dotenv_exists": _DOTENV_PATH.exists(),
        "driver_module": "oracledb",
        "driver_available": False,
        "thick_mode_requested": thick_mode_requested,
        "thick_mode_initialized": _THICK_MODE_INITIALIZED,
        "client_lib_dir": client_lib_dir,
        "client_lib_dir_exists": bool(client_lib_dir and Path(client_lib_dir).exists()),
        "user_configured": bool(_clean_env(os.getenv("ORACLE_USER"))),
        "password_configured": bool(_clean_env(os.getenv("ORACLE_PASSWORD"))),
        "dsn_configured": False,
        "dsn_source": None,
        "missing_settings": [],
        "availability": "unknown",
    }

    try:
        import oracledb
    except ModuleNotFoundError:
        diagnostics["missing_settings"] = ["oracledb"]
        diagnostics["availability"] = "driver_missing"
        return diagnostics

    diagnostics["driver_available"] = True

    if _clean_env(os.getenv("ORACLE_DSN")):
        diagnostics["dsn_source"] = "ORACLE_DSN"
    elif _clean_env(os.getenv("ORACLE_HOST")) and _clean_env(os.getenv("ORACLE_SERVICE")):
        diagnostics["dsn_source"] = "ORACLE_HOST+ORACLE_SERVICE"
    elif _clean_env(os.getenv("ORACLE_HOST")) and _clean_env(os.getenv("ORACLE_SID")):
        diagnostics["dsn_source"] = "ORACLE_HOST+ORACLE_SID"

    diagnostics["dsn_configured"] = bool(_build_dsn(oracledb))

    missing_settings: list[str] = []
    if not diagnostics["user_configured"]:
        missing_settings.append("ORACLE_USER")
    if not diagnostics["password_configured"]:
        missing_settings.append("ORACLE_PASSWORD")
    if not diagnostics["dsn_configured"]:
        missing_settings.append(
            "ORACLE_DSN or ORACLE_HOST with ORACLE_SERVICE/ORACLE_SID"
        )
    if thick_mode_requested and not client_lib_dir:
        missing_settings.append("ORACLE_CLIENT_LIB_DIR")

    diagnostics["missing_settings"] = missing_settings
    diagnostics["availability"] = "ready" if not missing_settings else "incomplete_settings"
    return diagnostics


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

    diagnostics = get_connection_diagnostics()
    try:
        import oracledb
    except ModuleNotFoundError:
        logger.warning(
            "Oracle connection unavailable: Python package '%s' is not installed. "
            "dotenv_path=%s",
            diagnostics["driver_module"],
            diagnostics["dotenv_path"],
        )
        return None

    _initialize_thick_mode(oracledb)

    user = _clean_env(os.getenv("ORACLE_USER"))
    password = _clean_env(os.getenv("ORACLE_PASSWORD"))
    dsn = _build_dsn(oracledb)

    if not all((user, password, dsn)):
        logger.warning(
            "Oracle connection settings are incomplete from %s. Missing: %s",
            diagnostics["dotenv_path"],
            diagnostics["missing_settings"],
        )
        return None

    return oracledb.connect(user=user, password=password, dsn=dsn)
