from __future__ import annotations

from secrets import compare_digest

from fastapi import Depends, Header, HTTPException, status

from .config import APISettings, get_settings


def _raise_unauthorized(message: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "error_code": "unauthorized",
            "message": message,
        },
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_bearer_token(
    authorization: str | None = Header(default=None),
    settings: APISettings = Depends(get_settings),
) -> None:
    if not authorization:
        _raise_unauthorized("Missing Authorization header.")

    parts = authorization.strip().split(" ")
    if len(parts) != 2 or parts[0] != "Bearer" or not parts[1].strip():
        _raise_unauthorized("Authorization header must use format: Bearer <token>.")

    provided_token = parts[1].strip()
    if not compare_digest(provided_token, settings.api_bearer_token):
        _raise_unauthorized("Invalid bearer token.")
