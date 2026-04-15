from __future__ import annotations

import logging

from fastapi import FastAPI

from api_service.config import get_settings, load_environment
from api_service.routes.enrichment import router as enrichment_router
from api_service.routes.v1 import router as v1_router

load_environment()
get_settings()


def _configure_logging() -> None:
    api_logger = logging.getLogger("api_service")
    if api_logger.handlers:
        return

    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("ts=%(asctime)s level=%(levelname)s logger=%(name)s message=%(message)s")
    )
    api_logger.addHandler(handler)
    api_logger.setLevel(logging.INFO)
    api_logger.propagate = False


_configure_logging()

app = FastAPI(
    title="Proxy Mapping Pipeline API",
    version="1.0.0",
    description="Thin FastAPI wrapper around existing proxy mapping pipeline entrypoints.",
)
app.include_router(v1_router)
app.include_router(enrichment_router)
