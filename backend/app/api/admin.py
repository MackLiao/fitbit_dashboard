"""Explicit administrator-only account and study management routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select

from app.api.dependencies import AuthContext, require_admin_read, require_admin_write
from app.api.exports import export_receipt
from app.api.job_receipts import job_receipt
from app.db import DatabaseSession
from app.exports import requeue_export_for_admin
from app.jobs import requeue_job_for_admin
from app.models import (
    AuditEvent,
    ExportJob,
    IngestionJob,
    Invitation,
    Membership,
    MembershipRole,
    SourceConnection,
    SourceConnectionStatus,
    Study,
    User,
)
from app.publication import PublicationAuthorizationError, assert_collection_authorized
from app.schemas import (
    AdminUserResponse,
    AdminUserUpdateRequest,
    AuditEventResponse,
    CreatedInvitationResponse,
    ExportReceipt,
    InvitationCreateRequest,
    InvitationResponse,
    JobReceipt,
    MembershipCreateRequest,
    MembershipResponse,
    MembershipUpdateRequest,
    StudyCreateRequest,
    StudyResponse,
    StudyUpdateRequest,
)
from app.security import generate_token, hash_token, normalize_email, record_audit

router = APIRouter(prefix="/api/admin", tags=["administration"])


def _not_found(kind: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{kind} was not found.")


@router.get("/jobs", response_model=list[JobReceipt])
def list_jobs(
    db: DatabaseSession, _: AuthContext = Depends(require_admin_read)
) -> list[JobReceipt]:
    """List safe queue receipts without participant, storage, or source-account metadata."""

    jobs = db.scalars(select(IngestionJob).order_by(IngestionJob.created_at.desc()))
    return [job_receipt(job) for job in jobs]


@router.post(
    "/jobs/{job_id}/retry", response_model=JobReceipt, status_code=status.HTTP_202_ACCEPTED
)
def retry_job(
    job_id: uuid.UUID,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> JobReceipt:
    """Requeue a final job only while collection remains live for its owner."""

    job = db.scalar(
        select(IngestionJob)
        .execution_options(populate_existing=True)
        .where(IngestionJob.id == job_id)
        .with_for_update()
    )
    if job is None:
        raise _not_found("Job")
    try:
        assert_collection_authorized(db, job.participant_id)
    except PublicationAuthorizationError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    if job.source_connection_id is not None:
        source = db.scalar(
            select(SourceConnection)
            .execution_options(populate_existing=True)
            .where(SourceConnection.id == job.source_connection_id)
            .with_for_update()
        )
        if source is None or source.status != SourceConnectionStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The source connection is disconnected.",
            )
    try:
        requeue_job_for_admin(db, job)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    record_audit(
        db,
        event_type="job.retried",
        target_type="ingestion_job",
        target_id=job.id,
        actor_user_id=auth.user.id,
        details={"kind": job.kind.value},
    )
    return job_receipt(job)


@router.get("/exports", response_model=list[ExportReceipt])
def list_exports(
    db: DatabaseSession, _: AuthContext = Depends(require_admin_read)
) -> list[ExportReceipt]:
    """Inspect operational export receipts without artifact paths or health data."""

    jobs = db.scalars(select(ExportJob).order_by(ExportJob.created_at.desc(), ExportJob.id.desc()))
    return [export_receipt(job) for job in jobs]


@router.post(
    "/exports/{export_id}/retry", response_model=ExportReceipt, status_code=status.HTTP_202_ACCEPTED
)
def retry_export(
    export_id: uuid.UUID,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> ExportReceipt:
    job = db.scalar(
        select(ExportJob)
        .execution_options(populate_existing=True)
        .where(ExportJob.id == export_id)
        .with_for_update()
    )
    if job is None:
        raise _not_found("Export")
    try:
        requeue_export_for_admin(db, job)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    record_audit(
        db,
        event_type="export.retried",
        target_type="export_job",
        target_id=job.id,
        actor_user_id=auth.user.id,
        study_id=job.study_id,
        details={"resolution": job.resolution.value, "participant_count": job.participant_count},
    )
    return export_receipt(job)


@router.get("/studies", response_model=list[StudyResponse])
def list_studies(db: DatabaseSession, _: AuthContext = Depends(require_admin_read)) -> list[Study]:
    return list(db.scalars(select(Study).order_by(Study.code)))


@router.post("/studies", response_model=StudyResponse, status_code=status.HTTP_201_CREATED)
def create_study(
    payload: StudyCreateRequest,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> Study:
    if db.scalar(select(Study.id).where(Study.code == payload.code)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Study code already exists."
        )
    study = Study(code=payload.code, name=payload.name)
    db.add(study)
    db.flush()
    record_audit(
        db,
        event_type="study.created",
        target_type="study",
        target_id=study.id,
        actor_user_id=auth.user.id,
        study_id=study.id,
        details={"code": study.code},
    )
    return study


@router.patch("/studies/{study_id}", response_model=StudyResponse)
def update_study(
    study_id: uuid.UUID,
    payload: StudyUpdateRequest,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> Study:
    study = db.scalar(select(Study).where(Study.id == study_id).with_for_update())
    if study is None:
        raise _not_found("Study")
    changes = payload.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No study changes were supplied.",
        )
    if "consent_version" in changes or "consent_text" in changes:
        if (
            not payload.consent_version
            or not payload.consent_text
            or payload.consent_version.startswith("demo-")
        ):
            raise HTTPException(
                status_code=422,
                detail="Supply a non-demo version and the full approved study consent text.",
            )
        # Versions are immutable; evidence retains the exact accepted text.
        from app.models import ConsentRecord, Enrollment

        prior = db.scalar(
            select(ConsentRecord.id)
            .join(Enrollment)
            .where(
                Enrollment.study_id == study.id,
                ConsentRecord.document_version == payload.consent_version,
                ConsentRecord.document_text != payload.consent_text,
            )
        )
        if prior or (
            study.consent_version == payload.consent_version
            and study.consent_text != payload.consent_text
        ):
            raise HTTPException(
                status_code=409, detail="Use a new version when changing the consent text."
            )
    for key, value in changes.items():
        setattr(study, key, value)
    record_audit(
        db,
        event_type="study.updated",
        target_type="study",
        target_id=study.id,
        actor_user_id=auth.user.id,
        study_id=study.id,
        details={"fields": sorted(changes)},
    )
    return study


@router.get("/users", response_model=list[AdminUserResponse])
def list_users(db: DatabaseSession, _: AuthContext = Depends(require_admin_read)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.email)))


@router.patch("/users/{user_id}", response_model=AdminUserResponse)
def update_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdateRequest,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise _not_found("User")
    user.is_active = payload.is_active
    record_audit(
        db,
        event_type="user.active_changed",
        target_type="user",
        target_id=user.id,
        actor_user_id=auth.user.id,
        details={"is_active": user.is_active},
    )
    return user


@router.get("/invitations", response_model=list[InvitationResponse])
def list_invitations(
    db: DatabaseSession, _: AuthContext = Depends(require_admin_read)
) -> list[Invitation]:
    return list(db.scalars(select(Invitation).order_by(Invitation.created_at.desc())))


@router.post(
    "/invitations", response_model=CreatedInvitationResponse, status_code=status.HTTP_201_CREATED
)
def create_invitation(
    payload: InvitationCreateRequest,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> CreatedInvitationResponse:
    if payload.study_id is not None:
        study = db.get(Study, payload.study_id)
        if study is None:
            raise _not_found("Study")
        if not study.is_active:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Study is inactive.")
    token = generate_token()
    invitation = Invitation(
        email=normalize_email(str(payload.email)),
        role=payload.role,
        study_id=payload.study_id,
        token_hash=hash_token(token),
        expires_at=datetime.now(UTC) + timedelta(hours=payload.expires_in_hours),
        created_by_user_id=auth.user.id,
    )
    db.add(invitation)
    db.flush()
    record_audit(
        db,
        event_type="invitation.created",
        target_type="invitation",
        target_id=invitation.id,
        actor_user_id=auth.user.id,
        study_id=invitation.study_id,
        details={"role": invitation.role.value, "expires_in_hours": payload.expires_in_hours},
    )
    acceptance_url = (
        f"{request.app.state.settings.public_web_origin.rstrip('/')}/accept-invitation?"
        f"{urlencode({'token': token})}"
    )
    return CreatedInvitationResponse(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        study_id=invitation.study_id,
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        revoked_at=invitation.revoked_at,
        created_at=invitation.created_at,
        token=token,
        acceptance_url=acceptance_url,
    )


@router.post("/invitations/{invitation_id}/revoke", response_model=InvitationResponse)
def revoke_invitation(
    invitation_id: uuid.UUID,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> Invitation:
    """Atomically revoke a pending invitation without changing accepted access."""

    with db.begin_nested():
        invitation = db.scalar(
            select(Invitation).where(Invitation.id == invitation_id).with_for_update()
        )
        if invitation is None:
            raise _not_found("Invitation")
        if invitation.accepted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An accepted invitation cannot be revoked.",
            )
        if invitation.revoked_at is None:
            invitation.revoked_at = datetime.now(UTC)
            record_audit(
                db,
                event_type="invitation.revoked",
                target_type="invitation",
                target_id=invitation.id,
                actor_user_id=auth.user.id,
                study_id=invitation.study_id,
                details={"role": invitation.role.value},
            )
            db.flush()
    return invitation


@router.get("/memberships", response_model=list[MembershipResponse])
def list_memberships(
    db: DatabaseSession, _: AuthContext = Depends(require_admin_read)
) -> list[Membership]:
    return list(db.scalars(select(Membership).order_by(Membership.created_at)))


@router.post("/memberships", response_model=MembershipResponse, status_code=status.HTTP_201_CREATED)
def create_membership(
    payload: MembershipCreateRequest,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> Membership:
    if db.get(User, payload.user_id) is None:
        raise _not_found("User")
    if payload.study_id is not None and db.get(Study, payload.study_id) is None:
        raise _not_found("Study")
    existing = db.scalar(
        select(Membership).where(
            Membership.user_id == payload.user_id,
            Membership.study_id == payload.study_id,
            Membership.role == payload.role,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Membership already exists."
        )
    membership = Membership(
        user_id=payload.user_id,
        study_id=payload.study_id,
        role=payload.role,
        is_active=True,
    )
    db.add(membership)
    db.flush()
    record_audit(
        db,
        event_type="membership.created",
        target_type="membership",
        target_id=membership.id,
        actor_user_id=auth.user.id,
        study_id=membership.study_id,
        details={"role": membership.role.value, "is_active": membership.is_active},
    )
    return membership


@router.patch("/memberships/{membership_id}", response_model=MembershipResponse)
def update_membership(
    membership_id: uuid.UUID,
    payload: MembershipUpdateRequest,
    db: DatabaseSession,
    auth: AuthContext = Depends(require_admin_write),
) -> Membership:
    membership = db.get(Membership, membership_id)
    if membership is None:
        raise _not_found("Membership")
    changes = payload.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No membership changes were supplied.",
        )
    new_role = changes.get("role", membership.role)
    if membership.study_id is None and new_role != MembershipRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Global memberships are admin-only.",
        )
    if membership.study_id is not None and new_role != MembershipRole.RESEARCHER:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Study memberships are researcher-only.",
        )
    for key, value in changes.items():
        setattr(membership, key, value)
    record_audit(
        db,
        event_type="membership.updated",
        target_type="membership",
        target_id=membership.id,
        actor_user_id=auth.user.id,
        study_id=membership.study_id,
        details={"fields": sorted(changes)},
    )
    return membership


@router.get("/audits", response_model=list[AuditEventResponse])
def list_audits(
    db: DatabaseSession,
    limit: int = 100,
    _: AuthContext = Depends(require_admin_read),
) -> list[AuditEvent]:
    bounded_limit = max(1, min(limit, 250))
    return list(
        db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(bounded_limit))
    )
