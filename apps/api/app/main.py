from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.adapters.db import dispose_engine
from app.api.v1 import (
    aggregators,
    assistant,
    auth,
    bookings,
    demo,
    events,
    intelligence,
    operations,
    queue,
    whatsapp,
)
from app.core.config import get_settings
from app.core.errors import AppError

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger("tablepilot.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title="TablePilot AI API",
        version="0.1.0",
        lifespan=lifespan,
    )

    allowed_origins = [
        settings.PUBLIC_APP_URL,
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(dict.fromkeys(allowed_origins)),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["ETag", "X-Correlation-ID", "X-Idempotent-Replay"],
    )

    @app.middleware("http")
    async def correlation_id_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        corr_id = request.headers.get("X-Correlation-ID") or str(uuid4())
        request.state.correlation_id = corr_id
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = corr_id
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        corr_id = getattr(request.state, "correlation_id", None)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                    "correlation_id": corr_id,
                }
            },
        )

    app.include_router(auth.router, prefix="/v1")
    app.include_router(bookings.router, prefix="/v1")
    app.include_router(queue.router, prefix="/v1")
    app.include_router(operations.router, prefix="/v1")
    app.include_router(events.router, prefix="/v1")
    app.include_router(demo.router, prefix="/v1")
    app.include_router(intelligence.router, prefix="/v1")
    app.include_router(assistant.router, prefix="/v1")
    app.include_router(whatsapp.router, prefix="/v1")
    app.include_router(aggregators.router, prefix="/v1")
    return app


app = create_app()
