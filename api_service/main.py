from __future__ import annotations

import logging

from fastapi import FastAPI

from api_service.routes.v1 import router as v1_router
from mapping_core.service import get_proxy_catalog_state, initialize_proxy_catalog
from pipeline.mapping_cache import initialize_cache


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
    title="Mapping Service",
    version="1.0.0",
    description="Standalone proxy mapping service exposing deterministic mapping endpoints.",
)


@app.on_event("startup")
def _initialize_service_state() -> None:
    initialize_cache()
    initialize_proxy_catalog()
    logging.getLogger("api_service").info(
        "Proxy catalog startup state: %s",
        get_proxy_catalog_state(),
    )


app.include_router(v1_router)
