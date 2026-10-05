"""Patient-owned contribution uploads, durable receipts, and synthetic source controls."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as OrmSession

from app.api.dependencies import AuthContext, csrf_auth, current_auth
from app.api.job_receipts import job_receipt
from app.db import DatabaseSession
from app.jobs import cancel_source_jobs, create_import_job, create_source_sync_job
from app.models import (
    ContributionKind,
    GoogleGrant,
    GoogleOAuthAttempt,
    IngestionJob,
    JobKind,
    JobStatus,
    Participant,
    RawContribution,
    SourceConnection,
    SourceConnectionStatus,
    SourceProvider,
)
from app.providers import build_mock_archive
from app.publication import PublicationAuthorizationError, assert_collection_authorized
from app.schemas import (
    JobReceipt,
    ProviderAvailabilityResponse,
    SourceConnectResponse,
    SourceStatusResponse,
)
from app.storage import PrivateStorage

router = APIRouter(prefix="/api/patient", tags=["patient contributions"])
_ZIP_CONTENT_TYPES = {"application/zip", "application/x-zip-compressed", "application/octet-stream"}


def _synthetic_mode_enabled(request: Request) -> bool:
    settings = request.app.state.settings
    return bool(settings.demo_mode and settings.app_env != "production")


def _require_synthetic_mode(request: Request) -> None:
    if not _synthetic_mode_enabled(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Synthetic archive upload and mock collection are available only in explicit "
                "non-production demo mode."
            ),
        )


def _owned_participant(db: OrmSession, auth: AuthContext) -> Participant:
    participant = db.scalar(select(Participant).where(Participant.user_id == auth.user.id))
    if participant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A patient participant record is required for this route.",
        )
    return participant


def _require_collection_authorization(db: OrmSession, participant_id: uuid.UUID) -> None:
    try:
        assert_collection_authorized(db, participant_id)
    except PublicationAuthorizationError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


def _source_status(source: SourceConnection, db: OrmSession | None = None) -> SourceStatusResponse:
    from app.google_connection import SCOPE_BY_METRIC

    grant = (
        db.get(GoogleGrant, source.id)
        if db is not None
        and source.provider == SourceProvider.GOOGLE_HEALTH
        and source.status != SourceConnectionStatus.DISCONNECTED
        else None
    )
    return SourceStatusResponse(
        id=source.id,
        provider=source.provider,
        is_mock=source.provider == SourceProvider.MOCK,
        status=source.status,
        next_sync_at=source.next_sync_at,
        last_synced_at=source.last_synced_at,
        last_error_code=source.last_error_code,
        disconnected_at=source.disconnected_at,
        granted_metrics=[
            metric for metric, scope in SCOPE_BY_METRIC.items() if grant and scope in grant.scopes
        ],
        backfill_complete=grant.backfill_complete if grant else None,
        history_next_date=grant.history_next if grant else None,
    )


async def _read_upload(upload: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(min(64 * 1024, max_bytes + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Upload exceeds the configured size limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("/providers/status", response_model=ProviderAvailabilityResponse)
def provider_status(
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> ProviderAvailabilityResponse:
    _owned_participant(db, auth)
    enabled = _synthetic_mode_enabled(request)
    return ProviderAvailabilityResponse(
        demo_mode=enabled,
        mock_available=enabled,
        live_google_available=bool(
            request.app.state.settings.google_health_enabled and not enabled
        ),
        synthetic_notice=("Synthetic demonstration only. Mock sources are not Google accounts."),
    )


@router.get("/contributions/sample")
def download_sample_archive(
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> Response:
    _owned_participant(db, auth)
    _require_synthetic_mode(request)
    return Response(
        content=build_mock_archive(uuid.UUID("00000000-0000-0000-0000-000000000001")),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="fieldwork-sample.zip"'},
    )


@router.post(
    "/contributions/upload", response_model=JobReceipt, status_code=status.HTTP_202_ACCEPTED
)
async def queue_upload(
    request: Request,
    db: DatabaseSession,
    file: UploadFile = File(...),
    auth: AuthContext = Depends(csrf_auth),
):
    _require_synthetic_mode(request)
    participant = _owned_participant(db, auth)
    _require_collection_authorization(db, participant.id)
    if file.content_type not in _ZIP_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Upload must be a ZIP archive using the documented synthetic fixture format.",
        )
    payload = await _read_upload(file, request.app.state.settings.upload_max_bytes)
    digest = hashlib.sha256(payload).hexdigest()
    existing = db.scalar(
        select(RawContribution)
        .where(
            RawContribution.participant_id == participant.id,
            RawContribution.content_digest == digest,
            RawContribution.kind == ContributionKind.UPLOAD,
        )
        .with_for_update()
    )
    if existing is not None:
        existing_job = db.scalar(
            select(IngestionJob)
            .where(IngestionJob.raw_contribution_id == existing.id)
            .order_by(IngestionJob.created_at.desc())
            .limit(1)
        )
        if existing_job is not None:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=job_receipt(existing_job).model_dump(mode="json"),
            )
    storage = PrivateStorage(request.app.state.settings.private_storage_root)
    stored = storage.write_raw(payload, suffix=".zip")
    raw = RawContribution(
        participant_id=participant.id,
        kind=ContributionKind.UPLOAD,
        content_digest=stored.content_digest,
        relative_path=stored.relative_path,
        source_label="uploaded-synthetic-archive",
        parser_version="fitbit-research-export/v1",
        is_synthetic=True,
        received_by_user_id=auth.user.id,
    )
    db.add(raw)
    db.flush()
    job = create_import_job(db, participant.id, raw, requested_by_user_id=auth.user.id)
    return job_receipt(job)


@router.get("/contributions", response_model=list[JobReceipt])
def list_contributions(
    db: DatabaseSession, auth: AuthContext = Depends(current_auth)
) -> list[JobReceipt]:
    participant = _owned_participant(db, auth)
    jobs = db.scalars(
        select(IngestionJob)
        .where(IngestionJob.participant_id == participant.id)
        .order_by(IngestionJob.created_at.desc())
    )
    return [job_receipt(job) for job in jobs]


@router.get("/jobs/{job_id}", response_model=JobReceipt)
def get_job(
    job_id: uuid.UUID,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> JobReceipt:
    participant = _owned_participant(db, auth)
    job = db.scalar(
        select(IngestionJob).where(
            IngestionJob.id == job_id, IngestionJob.participant_id == participant.id
        )
    )
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Contribution job was not found."
        )
    return job_receipt(job)


@router.get("/sources", response_model=list[SourceStatusResponse])
def list_sources(
    db: DatabaseSession, auth: AuthContext = Depends(current_auth)
) -> list[SourceStatusResponse]:
    participant = _owned_participant(db, auth)
    sources = db.scalars(
        select(SourceConnection)
        .where(SourceConnection.participant_id == participant.id)
        .order_by(SourceConnection.created_at)
    )
    return [_source_status(source, db) for source in sources]


@router.post(
    "/sources/mock/connect",
    response_model=SourceConnectResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def connect_mock_source(
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> SourceConnectResponse:
    _require_synthetic_mode(request)
    participant = _owned_participant(db, auth)
    _require_collection_authorization(db, participant.id)
    source = db.scalar(
        select(SourceConnection)
        .execution_options(populate_existing=True)
        .where(
            SourceConnection.participant_id == participant.id,
            SourceConnection.provider == SourceProvider.MOCK,
        )
        .with_for_update()
    )
    now = datetime.now(UTC)
    next_scheduled_sync = now + timedelta(
        minutes=request.app.state.settings.mock_sync_interval_minutes
    )
    if source is None:
        source = SourceConnection(
            participant_id=participant.id,
            provider=SourceProvider.MOCK,
            status=SourceConnectionStatus.ACTIVE,
            next_sync_at=next_scheduled_sync,
        )
        db.add(source)
        db.flush()
    else:
        source.status = SourceConnectionStatus.ACTIVE
        source.disconnected_at = None
        source.last_error_code = None
        source.next_sync_at = next_scheduled_sync
    queued = db.scalar(
        select(IngestionJob)
        .where(
            IngestionJob.source_connection_id == source.id,
            IngestionJob.kind == JobKind.SYNC_SOURCE,
            IngestionJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
        )
        .order_by(IngestionJob.created_at.desc())
        .limit(1)
    )
    if queued is None:
        queued = create_source_sync_job(
            db, participant.id, source.id, requested_by_user_id=auth.user.id
        )
    return SourceConnectResponse(source=_source_status(source, db), job=job_receipt(queued))


@router.post("/sources/{source_id}/disconnect", response_model=SourceStatusResponse)
def disconnect_source(
    source_id: uuid.UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> SourceStatusResponse:
    participant = _owned_participant(db, auth)
    source_exists = db.scalar(
        select(SourceConnection.id).where(
            SourceConnection.id == source_id,
            SourceConnection.participant_id == participant.id,
        )
    )
    if source_exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Source connection was not found."
        )
    # Lock jobs before the source.  A worker has already locked its job when it
    # verifies the source at publication time, so this shared order avoids an
    # inverse job/source lock cycle and closes any live attempt receipt.
    disconnected_at = datetime.now(UTC)
    cancel_source_jobs(db, source_id, now=disconnected_at)
    source = db.scalar(
        select(SourceConnection)
        .execution_options(populate_existing=True)
        .where(SourceConnection.id == source_id, SourceConnection.participant_id == participant.id)
        .with_for_update()
    )
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Source connection was not found."
        )
    if source.provider == SourceProvider.GOOGLE_HEALTH:
        from app.google_connection import (
            GoogleConnectionError,
            decrypt_secret,
            revoke_refresh_token,
        )

        grant = db.get(GoogleGrant, source.id)
        if grant:
            try:
                token = decrypt_secret(
                    request.app.state.settings, str(source.id), grant.encrypted_refresh_token
                )
                background_tasks.add_task(revoke_refresh_token, token)
            except GoogleConnectionError:
                pass
            db.delete(grant)
        db.execute(delete(GoogleOAuthAttempt).where(GoogleOAuthAttempt.source_id == source.id))
        source.generation = uuid.uuid4()
    source.status = SourceConnectionStatus.DISCONNECTED
    source.next_sync_at = None
    source.disconnected_at = disconnected_at
    source.last_error_code = "source_disconnected"
    return _source_status(source, db)


@router.post(
    "/sources/{source_id}/sync", response_model=JobReceipt, status_code=status.HTTP_202_ACCEPTED
)
def sync_source_now(
    source_id: uuid.UUID,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> JobReceipt:
    participant = _owned_participant(db, auth)
    _require_collection_authorization(db, participant.id)
    source = db.scalar(
        select(SourceConnection)
        .execution_options(populate_existing=True)
        .where(SourceConnection.id == source_id, SourceConnection.participant_id == participant.id)
        .with_for_update()
    )
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Source connection was not found."
        )
    if source.provider == SourceProvider.GOOGLE_HEALTH:
        from app.api.google import require_google

        require_google(request)
        try:
            assert_collection_authorized(db, participant.id, real=True)
        except PublicationAuthorizationError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
    else:
        _require_synthetic_mode(request)
    if source.status != SourceConnectionStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Source connection is disconnected."
        )
    source.last_error_code = None
    source.next_sync_at = datetime.now(UTC) + timedelta(
        minutes=request.app.state.settings.mock_sync_interval_minutes
    )
    queued = db.scalar(
        select(IngestionJob)
        .where(
            IngestionJob.source_connection_id == source.id,
            IngestionJob.kind == JobKind.SYNC_SOURCE,
            IngestionJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
        )
        .order_by(IngestionJob.created_at.desc())
        .limit(1)
    )
    if queued is None:
        queued = create_source_sync_job(
            db, participant.id, source.id, requested_by_user_id=auth.user.id
        )
    return job_receipt(queued)
