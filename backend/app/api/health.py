"""Unauthenticated operational health and safe runtime capability contracts."""

from fastapi import APIRouter, Request

from app.schemas import HealthResponse, RuntimeConfigResponse

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="fieldwork-api")


@router.get("/runtime", response_model=RuntimeConfigResponse)
def runtime_config(request: Request) -> RuntimeConfigResponse:
    """Expose demo/provider availability before login without paths, tokens, or account state."""

    settings = request.app.state.settings
    demo_mode = bool(settings.demo_mode and settings.app_env != "production")
    return RuntimeConfigResponse(
        demo_mode=demo_mode,
        mock_provider_available=demo_mode,
        live_google_available=False,
        synthetic_archive_import_available=demo_mode,
    )
