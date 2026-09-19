"""Single-use invitation acceptance with safe existing-account handling."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.api.auth import _set_session_cookie
from app.api.dependencies import AuthContext, optional_auth
from app.db import DatabaseSession
from app.models import (
    Enrollment,
    EnrollmentStatus,
    Invitation,
    Membership,
    MembershipRole,
    Participant,
    User,
)
from app.schemas import InvitationAcceptanceResponse, InvitationAcceptRequest
from app.security import (
    IssuedSession,
    hash_password,
    hash_token,
    issue_session,
    normalize_email,
    record_audit,
    validate_csrf,
    verify_password,
)

router = APIRouter(prefix="/api/invitations", tags=["invitations"])


def _participant_code() -> str:
    return f"P-{uuid.uuid4().hex[:10].upper()}"


def _ensure_membership(db: OrmSession, invitation: Invitation, user: User) -> None:
    existing = db.scalar(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.study_id == invitation.study_id,
            Membership.role == invitation.role,
        )
    )
    if existing is None:
        db.add(
            Membership(
                user_id=user.id, study_id=invitation.study_id, role=invitation.role, is_active=True
            )
        )
    else:
        existing.is_active = True


def _ensure_patient_enrollment(
    db: OrmSession, invitation: Invitation, user: User
) -> tuple[Enrollment, Participant]:
    participant = db.scalar(select(Participant).where(Participant.user_id == user.id))
    if participant is None:
        participant = Participant(user_id=user.id, participant_code=_participant_code())
        db.add(participant)
        db.flush()
    enrollment = db.scalar(
        select(Enrollment).where(
            Enrollment.participant_id == participant.id,
            Enrollment.study_id == invitation.study_id,
        )
    )
    if enrollment is None:
        enrollment = Enrollment(
            participant_id=participant.id,
            study_id=invitation.study_id,
            status=EnrollmentStatus.PENDING_CONSENT,
            is_eligible=True,
            sharing_enabled=False,
        )
        db.add(enrollment)
        db.flush()
    return enrollment, participant


@router.post(
    "/accept", response_model=InvitationAcceptanceResponse, status_code=status.HTTP_201_CREATED
)
def accept_invitation(
    payload: InvitationAcceptRequest,
    request: Request,
    response: Response,
    db: DatabaseSession,
    authenticated: AuthContext | None = Depends(optional_auth),
) -> InvitationAcceptanceResponse:
    """Consume an invite once without ever storing or auditing its plaintext token."""

    issued: IssuedSession | None = None
    participant: Participant | None = None
    enrollment: Enrollment | None = None
    account_created = False
    requires_login = False

    # An optional authenticated account lookup can already have started the
    # request transaction. A savepoint preserves the row lock in that same
    # transaction while keeping invitation consumption atomic.
    with db.begin_nested():
        invitation = db.scalar(
            select(Invitation)
            .where(Invitation.token_hash == hash_token(payload.token))
            .with_for_update()
        )
        if invitation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Invitation was not found."
            )
        if invitation.accepted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Invitation was already accepted."
            )
        if invitation.revoked_at is not None:
            raise HTTPException(
                status_code=status.HTTP_410_GONE, detail="Invitation has been revoked."
            )
        if invitation.expires_at <= datetime.now(UTC):
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="Invitation has expired.")

        user = db.scalar(select(User).where(User.email == normalize_email(invitation.email)))
        if user is None:
            if payload.password is None or len(payload.password) < 12:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="A new invited account requires a password of at least 12 characters.",
                )
            user = User(
                email=normalize_email(invitation.email),
                password_hash=hash_password(payload.password),
            )
            db.add(user)
            db.flush()
            account_created = True
            issued = issue_session(
                db, user, lifetime_minutes=request.app.state.settings.session_lifetime_minutes
            )
        else:
            if not user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN, detail="This account is inactive."
                )
            if authenticated is not None:
                if authenticated.user.id != user.id:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="The signed-in account does not match this invitation.",
                    )
                if not validate_csrf(authenticated.session, request.headers.get("X-CSRF-Token")):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="A valid CSRF token is required.",
                    )
            elif payload.password is None or not verify_password(
                user.password_hash, payload.password
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=(
                        "Sign in or verify the existing account password to accept this invitation."
                    ),
                )
            else:
                # Password verification authorizes acceptance only; it never creates a session.
                requires_login = True

        if invitation.role in (MembershipRole.ADMIN, MembershipRole.RESEARCHER):
            _ensure_membership(db, invitation, user)
        else:
            enrollment, participant = _ensure_patient_enrollment(db, invitation, user)

        invitation.accepted_at = datetime.now(UTC)
        invitation.accepted_by_user_id = user.id
        record_audit(
            db,
            event_type="invitation.accepted",
            target_type="invitation",
            target_id=invitation.id,
            actor_user_id=user.id,
            study_id=invitation.study_id,
            details={"role": invitation.role.value, "account_created": account_created},
        )

    if issued is not None:
        _set_session_cookie(response, issued.token, settings=request.app.state.settings)
    return InvitationAcceptanceResponse(
        account_created=account_created,
        requires_login=requires_login,
        email=invitation.email,
        enrollment_id=enrollment.id if enrollment else None,
        participant_code=participant.participant_code if participant else None,
        csrf_token=issued.csrf_token if issued else None,
    )
