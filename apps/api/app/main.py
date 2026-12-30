from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.adapters.db import dispose_engine
from app.adapters.sse import start_revision_listener, stop_revision_listener
from app.api.v1 import (
    aggregators,
    assistant,
    auth,
    bookings,
    demo,
    events,
    intelligence,
    operations,
    pilot,
    queue,
    staff_admin,
    whatsapp,
)
from app.core.config import get_settings
from app.core.errors import AppError

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger("tablepilot.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    await start_revision_listener()
    yield
    await stop_revision_listener()
    await dispose_engine()


def create_app() -> FastAPI:
    app_settings = get_settings()
    app = FastAPI(
        title="TablePilot AI API",
        version="0.1.0",
        lifespan=lifespan,
    )

    if app_settings.is_production:
        allowed_origins = [app_settings.PUBLIC_APP_URL]
    else:
        allowed_origins = [
            app_settings.PUBLIC_APP_URL,
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(dict.fromkeys(allowed_origins)),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "Idempotency-Key",
            "If-Match",
            "X-Correlation-ID",
            "X-Hub-Signature-256",
            "X-Aggregator-Signature",
        ],
        expose_headers=["ETag", "X-Correlation-ID", "X-Idempotent-Replay", "Retry-After"],
    )

    @app.middleware("http")
    async def security_and_correlation_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        corr_id = request.headers.get("X-Correlation-ID") or str(uuid4())
        request.state.correlation_id = corr_id
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            path = request.url.path
            csrf_exempt = (
                path.startswith("/v1/public/")
                or path.startswith("/v1/webhooks/")
                or path in {
                    "/v1/auth/demo-login",
                    "/v1/auth/login",
                    "/v1/auth/invitations/accept",
                    "/v1/onboarding/start",
                    "/v1/guest/sessions/exchange",
                }
            )
            auth_header = request.headers.get("Authorization", "")
            staff_cookie = request.cookies.get("tp_staff_session")
            if not csrf_exempt and staff_cookie and not auth_header.startswith("Bearer "):
                origin = request.headers.get("Origin") or ""
                referer = request.headers.get("Referer") or ""
                allowed = {app_settings.PUBLIC_APP_URL.rstrip("/")}
                if not app_settings.is_production:
                    allowed.update({"http://localhost:3000", "http://127.0.0.1:3000"})
                source = origin or referer
                normalized = source.rstrip("/") if source else ""
                if not normalized or not any(
                    normalized == item or normalized.startswith(item + "/") for item in allowed
                ):
                    return JSONResponse(
                        status_code=403,
                        content={
                            "error": {
                                "code": "CSRF_REJECTED",
                                "message": "This write was blocked because the request origin is not trusted.",
                                "details": {},
                                "correlation_id": corr_id,
                            }
                        },
                    )
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = corr_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        corr_id = getattr(request.state, "correlation_id", None)
        headers: dict[str, str] = {}
        if exc.status_code == 429 and "retry_after_seconds" in exc.details:
            headers["Retry-After"] = str(exc.details["retry_after_seconds"])
        return JSONResponse(
            status_code=exc.status_code,
            headers=headers,
            content=jsonable_encoder(
                {
                    "error": {
                        "code": exc.code,
                        "message": exc.message,
                        "details": exc.details,
                        "correlation_id": corr_id,
                    }
                },
                custom_encoder={BaseException: str},
            ),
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
    app.include_router(staff_admin.router, prefix="/v1")
    app.include_router(pilot.router, prefix="/v1")
    return app


app = create_app()
