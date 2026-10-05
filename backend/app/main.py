"""Fieldwork FastAPI application factory."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.access import AccessDenied
from app.api import (
    admin,
    auth,
    contributions,
    exports,
    google,
    health,
    invitations,
    patient,
    research,
)
from app.config import Settings, get_settings
from app.db import create_database_engine, create_session_factory

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class _UploadTooLarge(Exception):
    pass


class UploadBodyLimitMiddleware:
    """Reject oversized archive requests before Starlette parses multipart form data."""

    def __init__(self, app: Callable[..., Awaitable[None]], *, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: dict[str, Any], receive, send) -> None:
        if scope["type"] != "http" or scope.get("path") != "/api/patient/contributions/upload":
            await self.app(scope, receive, send)
            return

        limit = self.settings.upload_max_bytes
        headers = dict(scope.get("headers", []))
        declared_length = headers.get(b"content-length")
        if declared_length is not None:
            try:
                if int(declared_length) > limit:
                    await JSONResponse(
                        status_code=413,
                        content={"detail": "Upload exceeds the configured size limit."},
                    )(scope, receive, send)
                    return
            except ValueError:
                # A malformed length does not bypass the stream counter below.
                pass

        received = 0
        response_started = False
        limit_exceeded = False
        limit_response_sent = False

        async def bounded_receive() -> dict[str, Any]:
            nonlocal received, limit_exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    limit_exceeded = True
                    raise _UploadTooLarge
            return message

        async def tracked_send(message: dict[str, Any]) -> None:
            nonlocal response_started, limit_response_sent
            # Starlette's multipart parser catches receive-side exceptions and
            # turns them into a generic 400.  The middleware owns the byte
            # limit, so replace that response with the controlled 413 receipt.
            if limit_exceeded:
                if not limit_response_sent:
                    limit_response_sent = True
                    await JSONResponse(
                        status_code=413,
                        content={"detail": "Upload exceeds the configured size limit."},
                    )(scope, receive, send)
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, bounded_receive, tracked_send)
        except _UploadTooLarge:
            if not response_started:
                await JSONResponse(
                    status_code=413,
                    content={"detail": "Upload exceeds the configured size limit."},
                )(scope, receive, tracked_send)
            else:
                raise


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct an app without migrations, seeds, or database connection side effects."""

    resolved_settings = settings or get_settings()
    engine = create_database_engine(resolved_settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        engine.dispose()

    app = FastAPI(
        title="Fieldwork API",
        version="0.1.0",
        description=(
            "Invitation-only research workspace API. Global administrators do not receive "
            "participant health-data access through this API."
        ),
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    app.add_middleware(UploadBodyLimitMiddleware, settings=resolved_settings)

    @app.middleware("http")
    async def validate_unsafe_origin(request: Request, call_next):
        if request.method in UNSAFE_METHODS:
            origin = request.headers.get("Origin")
            if origin not in resolved_settings.allowed_origins:
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": "A permitted Origin header is required for unsafe requests."
                    },
                )
        response = await call_next(request)
        if request.url.path.startswith("/api/patient/sources"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(AccessDenied)
    async def access_denied(_: Request, error: AccessDenied) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(error)})

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(invitations.router)
    app.include_router(admin.router)
    app.include_router(patient.router)
    app.include_router(contributions.router)
    app.include_router(google.router)
    app.include_router(research.router)
    app.include_router(exports.router)
    return app


app = create_app()
