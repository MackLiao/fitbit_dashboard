"""Central authorization helpers used by current and later data endpoints."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import joinedload

from app.models import (
    ConsentRecord,
    ConsentStatus,
    Enrollment,
    EnrollmentStatus,
    Membership,
    MembershipRole,
    Participant,
    Study,
    User,
)


class AccessDenied(Exception):
    """Raised when an authenticated identity lacks the requested application scope."""


@dataclass(frozen=True)
class ParticipantDataGrant:
    participant_id: uuid.UUID
    study_id: uuid.UUID | None
    mode: str


def user_is_admin(db: OrmSession, user_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(Membership.id).where(
                Membership.user_id == user_id,
                Membership.role == MembershipRole.ADMIN,
                Membership.is_active.is_(True),
                Membership.study_id.is_(None),
            )
        )
        is not None
    )


def require_admin(db: OrmSession, user: User) -> None:
    if not user_is_admin(db, user.id):
        raise AccessDenied("Administrator access is required.")


def get_owned_enrollment(
    db: OrmSession, user: User, enrollment_id: uuid.UUID, *, lock_for_update: bool = False
) -> Enrollment:
    """Load a patient-owned enrollment, optionally serializing its state changes.

    Locking only the Enrollment target keeps PostgreSQL from attempting to lock the
    nullable joinedload tables while the lock remains held through transaction commit.
    """

    statement = (
        select(Enrollment)
        .join(Enrollment.participant)
        .options(joinedload(Enrollment.participant), joinedload(Enrollment.study))
        .where(Enrollment.id == enrollment_id, Participant.user_id == user.id)
    )
    if lock_for_update:
        statement = statement.execution_options(populate_existing=True).with_for_update(
            of=Enrollment
        )
    enrollment = db.scalar(statement)
    if enrollment is None:
        raise AccessDenied("The enrollment does not belong to the current participant.")
    return enrollment


def latest_consent(db: OrmSession, enrollment_id: uuid.UUID) -> ConsentRecord | None:
    return db.scalar(
        select(ConsentRecord)
        .where(ConsentRecord.enrollment_id == enrollment_id)
        .order_by(ConsentRecord.revision.desc())
        .limit(1)
    )


def real_consent_matches(study: Study, consent: ConsentRecord | None) -> bool:
    return bool(
        consent is not None
        and consent.status == ConsentStatus.GRANTED
        and study.consent_version
        and not study.consent_version.startswith("demo-")
        and study.consent_text
        and consent.document_version == study.consent_version
        and consent.document_text == study.consent_text
    )


def enrollment_has_active_sharing_consent(db: OrmSession, enrollment: Enrollment) -> bool:
    consent = latest_consent(db, enrollment.id)
    return bool(
        enrollment.status == EnrollmentStatus.ACTIVE
        and enrollment.is_eligible
        and enrollment.sharing_enabled
        and enrollment.study.is_active
        and consent is not None
        and consent.status == ConsentStatus.GRANTED
        and (
            not enrollment.study.consent_version or real_consent_matches(enrollment.study, consent)
        )
    )


def authorize_participant_data_read(
    db: OrmSession, user: User, participant_id: uuid.UUID, *, study_id: uuid.UUID | None = None
) -> ParticipantDataGrant:
    """Authorize own-data access or a strict, consented researcher study relationship.

    A global admin membership deliberately never satisfies this data-read policy.
    """

    participant = db.get(Participant, participant_id)
    if participant is None:
        raise AccessDenied("The participant does not exist.")
    if participant.user_id == user.id:
        return ParticipantDataGrant(participant_id=participant.id, study_id=None, mode="patient")

    statement = (
        select(Enrollment)
        .join(Membership, Membership.study_id == Enrollment.study_id)
        .join(Study, Study.id == Enrollment.study_id)
        .options(joinedload(Enrollment.study))
        .where(
            Enrollment.participant_id == participant.id,
            Membership.user_id == user.id,
            Membership.role == MembershipRole.RESEARCHER,
            Membership.is_active.is_(True),
        )
        .order_by(Enrollment.created_at.desc())
    )
    if study_id is not None:
        statement = statement.where(Enrollment.study_id == study_id)
    for enrollment in db.scalars(statement):
        if enrollment_has_active_sharing_consent(db, enrollment):
            return ParticipantDataGrant(
                participant_id=participant.id, study_id=enrollment.study_id, mode="researcher"
            )
    raise AccessDenied("The current user is not authorized to read this participant's data.")
