"""Unauthenticated liveness, readiness, and safe runtime capability contracts."""

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.schemas import (
    HealthResponse,
    ReadinessFailureResponse,
    ReadinessResponse,
    RuntimeConfigResponse,
)

router = APIRouter(prefix="/api", tags=["health"])
EXPECTED_ALEMBIC_REVISION = "20261004_0009"


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="fieldwork-api")


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessFailureResponse}},
)
def readiness(request: Request, response: Response) -> ReadinessResponse | JSONResponse:
    """Confirm that this API can reach the database at the expected schema head.

    Liveness intentionally remains independent of PostgreSQL so a supervisor can
    distinguish a running process from an application that is able to serve
    requests. The failure body is stable and deliberately omits connection
    strings, database names, and filesystem details.
    """

    try:
        with request.app.state.engine.connect() as connection:
            schema_revisions = set(
                connection.scalars(text("SELECT version_num FROM alembic_version"))
            )
    except SQLAlchemyError:
        return JSONResponse(
            status_code=503,
            content=ReadinessFailureResponse(
                status="not_ready",
                service="fieldwork-api",
                detail="database is unavailable",
            ).model_dump(),
            headers={"Cache-Control": "no-store"},
        )
    if schema_revisions != {EXPECTED_ALEMBIC_REVISION}:
        return JSONResponse(
            status_code=503,
            content=ReadinessFailureResponse(
                status="not_ready",
                service="fieldwork-api",
                detail="database schema is not ready",
            ).model_dump(),
            headers={"Cache-Control": "no-store"},
        )
    response.headers["Cache-Control"] = "no-store"
    return ReadinessResponse(
        status="ready",
        service="fieldwork-api",
        schema_revision=EXPECTED_ALEMBIC_REVISION,
    )


@router.get("/runtime", response_model=RuntimeConfigResponse)
def runtime_config(request: Request) -> RuntimeConfigResponse:
    """Expose demo/provider availability before login without paths, tokens, or account state."""

    settings = request.app.state.settings
    demo_mode = bool(settings.demo_mode and settings.app_env != "production")
    return RuntimeConfigResponse(
        demo_mode=demo_mode,
        mock_provider_available=demo_mode,
        live_google_available=bool(settings.google_health_enabled and not demo_mode),
        synthetic_archive_import_available=demo_mode,
    )
