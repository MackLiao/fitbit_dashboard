"""Patient-owned participation, consent, and study-sharing controls."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import joinedload

from app.access import get_owned_enrollment, latest_consent
from app.api.dependencies import AuthContext, csrf_auth, current_auth
from app.config import DEMO_CONSENT_DOCUMENT_VERSION, DEMO_CONSENT_NOTICE, Settings
from app.db import DatabaseSession
from app.models import ConsentRecord, ConsentStatus, Enrollment, EnrollmentStatus, Participant
from app.schemas import ConsentGrantRequest, PatientParticipationResponse, SharingUpdateRequest
from app.security import record_audit

router = APIRouter(prefix="/api/patient", tags=["patient participation"])


def _demo_consent_available(settings: Settings, enrollment: Enrollment) -> bool:
    return bool(
        settings.demo_mode
        and settings.app_env != "production"
        and enrollment.status != EnrollmentStatus.WITHDRAWN
        and enrollment.is_eligible
    )


def _participation_response(
    db: OrmSession, enrollment: Enrollment, settings: Settings
) -> PatientParticipationResponse:
    consent = latest_consent(db, enrollment.id)
    return PatientParticipationResponse(
        enrollment_id=enrollment.id,
        study_id=enrollment.study_id,
        study_code=enrollment.study.code,
        study_name=enrollment.study.name,
        status=enrollment.status,
        is_eligible=enrollment.is_eligible,
        sharing_enabled=enrollment.sharing_enabled,
        consent_status=consent.status if consent else None,
        consent_document_version=consent.document_version if consent else None,
        demo_consent_available=_demo_consent_available(settings, enrollment),
        consent_notice=DEMO_CONSENT_NOTICE,
    )


@router.get("/participation", response_model=list[PatientParticipationResponse])
def list_participation(
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> list[PatientParticipationResponse]:
    enrollments = list(
        db.scalars(
            select(Enrollment)
            .join(Participant, Participant.id == Enrollment.participant_id)
            .options(joinedload(Enrollment.study))
            .where(Participant.user_id == auth.user.id)
            .order_by(Enrollment.enrolled_at.desc())
        )
    )
    return [
        _participation_response(db, enrollment, request.app.state.settings)
        for enrollment in enrollments
    ]


@router.post("/enrollments/{enrollment_id}/consent", response_model=PatientParticipationResponse)
def grant_consent(
    enrollment_id: uuid.UUID,
    payload: ConsentGrantRequest,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> PatientParticipationResponse:
    settings = request.app.state.settings
    if settings.app_env == "production" or not settings.demo_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demonstration consent is available only in explicit non-production demo mode.",
        )
    enrollment = get_owned_enrollment(db, auth.user, enrollment_id, lock_for_update=True)
    if enrollment.status == EnrollmentStatus.WITHDRAWN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Withdrawn participation cannot be reconsented.",
        )
    if not enrollment.is_eligible:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This participation is not eligible."
        )
    latest = latest_consent(db, enrollment.id)
    enrollment.status = EnrollmentStatus.ACTIVE
    consent = ConsentRecord(
        enrollment_id=enrollment.id,
        revision=(latest.revision if latest else 0) + 1,
        document_version=DEMO_CONSENT_DOCUMENT_VERSION,
        status=ConsentStatus.GRANTED,
        recorded_by_user_id=auth.user.id,
    )
    db.add(consent)
    record_audit(
        db,
        event_type="consent.granted",
        target_type="enrollment",
        target_id=enrollment.id,
        actor_user_id=auth.user.id,
        study_id=enrollment.study_id,
        details={"document_version": DEMO_CONSENT_DOCUMENT_VERSION},
    )
    db.flush()
    return _participation_response(db, enrollment, settings)


@router.post("/enrollments/{enrollment_id}/sharing", response_model=PatientParticipationResponse)
def update_sharing(
    enrollment_id: uuid.UUID,
    payload: SharingUpdateRequest,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> PatientParticipationResponse:
    enrollment = get_owned_enrollment(db, auth.user, enrollment_id, lock_for_update=True)
    latest = latest_consent(db, enrollment.id)
    if payload.enabled and (
        enrollment.status != EnrollmentStatus.ACTIVE
        or not enrollment.is_eligible
        or latest is None
        or latest.status != ConsentStatus.GRANTED
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Active, eligible participation with current consent is required before sharing."
            ),
        )
    enrollment.sharing_enabled = payload.enabled
    record_audit(
        db,
        event_type="sharing.updated",
        target_type="enrollment",
        target_id=enrollment.id,
        actor_user_id=auth.user.id,
        study_id=enrollment.study_id,
        details={"sharing_enabled": enrollment.sharing_enabled},
    )
    db.flush()
    return _participation_response(db, enrollment, request.app.state.settings)


@router.post("/enrollments/{enrollment_id}/withdraw", response_model=PatientParticipationResponse)
def withdraw_participation(
    enrollment_id: uuid.UUID,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> PatientParticipationResponse:
    enrollment = get_owned_enrollment(db, auth.user, enrollment_id, lock_for_update=True)
    if enrollment.status != EnrollmentStatus.WITHDRAWN:
        latest = latest_consent(db, enrollment.id)
        enrollment.status = EnrollmentStatus.WITHDRAWN
        enrollment.sharing_enabled = False
        enrollment.withdrawn_at = datetime.now(UTC)
        db.add(
            ConsentRecord(
                enrollment_id=enrollment.id,
                revision=(latest.revision if latest else 0) + 1,
                document_version=latest.document_version if latest else "withdrawal",
                status=ConsentStatus.WITHDRAWN,
                recorded_by_user_id=auth.user.id,
            )
        )
        record_audit(
            db,
            event_type="participation.withdrawn",
            target_type="enrollment",
            target_id=enrollment.id,
            actor_user_id=auth.user.id,
            study_id=enrollment.study_id,
            details={"sharing_enabled": False},
        )
    db.flush()
    return _participation_response(db, enrollment, request.app.state.settings)
