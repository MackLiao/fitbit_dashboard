"""Fieldwork FastAPI application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.access import AccessDenied
from app.api import admin, auth, health, invitations, patient
from app.config import Settings, get_settings
from app.db import create_database_engine, create_session_factory

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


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
        return await call_next(request)

    @app.exception_handler(AccessDenied)
    async def access_denied(_: Request, error: AccessDenied) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(error)})

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(invitations.router)
    app.include_router(admin.router)
    app.include_router(patient.router)
    return app


app = create_app()
