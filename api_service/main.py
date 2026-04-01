from __future__ import annotations

from fastapi import FastAPI

from api_service.routes.v1 import router as v1_router

app = FastAPI(
    title="Proxy Mapping Pipeline API",
    version="1.0.0",
    description="Thin FastAPI wrapper around existing proxy mapping pipeline entrypoints.",
)
app.include_router(v1_router)

