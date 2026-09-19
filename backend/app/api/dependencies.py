"""Reusable request authentication and authorization dependencies."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session as OrmSession

from app.access import user_is_admin
from app.db import DatabaseSession
from app.models import Membership, MembershipRole, Participant, Session, Study, User
from app.schemas import RoleAssignment
from app.security import lookup_active_session, validate_csrf


@dataclass(frozen=True)
class AuthContext:
    user: User
    session: Session
    session_token: str


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication is required."
    )


def current_auth(request: Request, db: DatabaseSession) -> AuthContext:
    token = request.cookies.get(request.app.state.settings.session_cookie_name)
    if not token:
        raise _unauthorized()
    session = lookup_active_session(db, token)
    if session is None:
        raise _unauthorized()
    return AuthContext(user=session.user, session=session, session_token=token)


def optional_auth(request: Request, db: DatabaseSession) -> AuthContext | None:
    token = request.cookies.get(request.app.state.settings.session_cookie_name)
    if not token:
        return None
    session = lookup_active_session(db, token)
    if session is None:
        raise _unauthorized()
    return AuthContext(user=session.user, session=session, session_token=token)


def csrf_auth(request: Request, auth: AuthContext = Depends(current_auth)) -> AuthContext:
    if not validate_csrf(auth.session, request.headers.get("X-CSRF-Token")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="A valid CSRF token is required."
        )
    return auth


def require_admin_read(
    db: DatabaseSession, auth: AuthContext = Depends(current_auth)
) -> AuthContext:
    if not user_is_admin(db, auth.user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access is required."
        )
    return auth


def require_admin_write(db: DatabaseSession, auth: AuthContext = Depends(csrf_auth)) -> AuthContext:
    if not user_is_admin(db, auth.user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access is required."
        )
    return auth


def active_role_assignments(db: OrmSession, user_id: uuid.UUID) -> list[RoleAssignment]:
    rows = db.execute(
        select(Membership, Study.code)
        .outerjoin(Study, Study.id == Membership.study_id)
        .where(
            Membership.user_id == user_id,
            Membership.is_active.is_(True),
            or_(
                Membership.role == MembershipRole.ADMIN,
                Study.is_active.is_(True),
            ),
        )
        .order_by(Membership.role, Study.code)
    )
    assignments = [
        RoleAssignment(role=membership.role, study_id=membership.study_id, study_code=study_code)
        for membership, study_code in rows
    ]
    if participant_id_for_user(db, user_id) is not None:
        assignments.append(RoleAssignment(role=MembershipRole.PATIENT, study_id=None))
    return assignments


def participant_id_for_user(db: OrmSession, user_id: uuid.UUID) -> uuid.UUID | None:
    """Return patient capability independent of enrollment status or study activity."""

    return db.scalar(select(Participant.id).where(Participant.user_id == user_id))
