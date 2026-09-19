"""Researcher export request, status, and authenticated download routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse

from app.api.dependencies import AuthContext, csrf_auth, current_auth
from app.db import DatabaseSession
from app.exports import (
    ExportAuthorizationError,
    ExportValidationError,
    authorize_export_download,
    create_export_job,
    get_requester_export,
    list_requester_exports,
)
from app.schemas import ExportCreateRequest, ExportReceipt
from app.storage import PrivateStorage, StoragePathError

router = APIRouter(prefix="/api/research", tags=["research exports"])


def export_receipt(job) -> ExportReceipt:
    """Keep filesystem metadata and selected participant identities out of all receipts."""

    return ExportReceipt(
        id=job.id,
        study_id=job.study_id,
        requested_start_date=job.requested_start_date,
        requested_end_date=job.requested_end_date,
        measures=list(job.measures),
        resolution=job.resolution,
        participant_count=job.participant_count,
        status=job.status,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        created_at=job.created_at,
        completed_at=job.completed_at,
        failure_code=job.failure_code,
        failure_detail=job.failure_detail,
        warnings=list(job.warnings),
        result_counts=dict(job.result_counts),
    )


def _forbidden(error: ExportAuthorizationError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error))


@router.post(
    "/studies/{study_id}/exports",
    response_model=ExportReceipt,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_export(
    study_id: uuid.UUID,
    payload: ExportCreateRequest,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> ExportReceipt:
    response.headers["Cache-Control"] = "no-store"
    try:
        job = create_export_job(
            db,
            auth.user,
            study_id,
            participant_ids=tuple(payload.participant_ids),
            start_date=payload.start_date,
            end_date=payload.end_date,
            measures=tuple(payload.measures),
            resolution=payload.resolution,
        )
    except ExportAuthorizationError as error:
        raise _forbidden(error) from error
    except ExportValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return export_receipt(job)


@router.get("/studies/{study_id}/exports", response_model=list[ExportReceipt])
def list_exports(
    study_id: uuid.UUID,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> list[ExportReceipt]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return [export_receipt(job) for job in list_requester_exports(db, auth.user, study_id)]
    except ExportAuthorizationError as error:
        raise _forbidden(error) from error


@router.get("/exports/{export_id}", response_model=ExportReceipt)
def get_export(
    export_id: uuid.UUID,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> ExportReceipt:
    response.headers["Cache-Control"] = "no-store"
    try:
        return export_receipt(get_requester_export(db, auth.user, export_id))
    except ExportAuthorizationError as error:
        raise _forbidden(error) from error


@router.get("/exports/{export_id}/download")
def download_export(
    export_id: uuid.UUID,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
):
    try:
        job = authorize_export_download(db, auth.user, export_id)
        storage = PrivateStorage(request.app.state.settings.private_storage_root)
    except ExportAuthorizationError as error:
        raise _forbidden(error) from error
    except ExportValidationError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    assert job.artifact_relative_path is not None
    try:
        handle = storage.open_for_stream(job.artifact_relative_path)
    except StoragePathError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The private export artifact is unavailable.",
            headers={"Cache-Control": "no-store"},
        ) from error
    return StreamingResponse(
        storage.iter_open_file(handle),
        media_type="application/zip",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="fieldwork-export-{job.id}.zip"',
        },
    )
