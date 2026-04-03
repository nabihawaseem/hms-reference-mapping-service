from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_DOTENV_PATH = _PROJECT_ROOT / ".env"


def _clean_env(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().strip("\"'")
    return cleaned or None


def load_environment() -> None:
    load_dotenv(dotenv_path=_DOTENV_PATH, override=False)


@dataclass(frozen=True)
class APISettings:
    api_bearer_token: str
    api_host: str
    api_port: int


@lru_cache(maxsize=1)
def get_settings() -> APISettings:
    load_environment()

    api_bearer_token = _clean_env(os.getenv("API_BEARER_TOKEN"))
    if not api_bearer_token:
        raise RuntimeError("API_BEARER_TOKEN must be set in the environment.")

    api_host = _clean_env(os.getenv("API_HOST")) or "127.0.0.1"
    api_port_raw = _clean_env(os.getenv("API_PORT")) or "8000"

    try:
        api_port = int(api_port_raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("API_PORT must be a valid integer.") from exc

    if not 1 <= api_port <= 65535:
        raise RuntimeError("API_PORT must be between 1 and 65535.")

    return APISettings(
        api_bearer_token=api_bearer_token,
        api_host=api_host,
        api_port=api_port,
    )
