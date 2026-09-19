"""Invitation-only password login and opaque session lifecycle routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.api.dependencies import (
    AuthContext,
    active_role_assignments,
    csrf_auth,
    current_auth,
    participant_id_for_user,
)
from app.db import DatabaseSession
from app.models import User
from app.schemas import CurrentUserResponse, LoginRequest, LoginResponse
from app.security import (
    derive_csrf_token,
    invalidate_session,
    issue_session,
    normalize_email,
    record_audit,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])


def _current_user_response(
    db: OrmSession, auth: AuthContext, csrf_token: str
) -> CurrentUserResponse:
    return CurrentUserResponse(
        id=auth.user.id,
        email=auth.user.email,
        roles=active_role_assignments(db, auth.user.id),
        participant_id=participant_id_for_user(db, auth.user.id),
        csrf_token=csrf_token,
    )


def _set_session_cookie(response: Response, token: str, *, settings) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_lifetime_minutes * 60,
        httponly=True,
        secure=bool(settings.cookie_secure),
        samesite="lax",
        path="/",
    )


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DatabaseSession,
) -> LoginResponse:
    user = db.scalar(select(User).where(User.email == normalize_email(str(payload.email))))
    if user is None or not verify_password(user.password_hash, payload.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="This account is inactive."
        )

    issued = issue_session(
        db, user, lifetime_minutes=request.app.state.settings.session_lifetime_minutes
    )
    record_audit(
        db, event_type="auth.login", target_type="user", target_id=user.id, actor_user_id=user.id
    )
    result = LoginResponse(
        id=user.id,
        email=user.email,
        roles=active_role_assignments(db, user.id),
        participant_id=participant_id_for_user(db, user.id),
        csrf_token=issued.csrf_token,
    )
    _set_session_cookie(response, issued.token, settings=request.app.state.settings)
    return result


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> Response:
    invalidate_session(auth.session)
    record_audit(
        db,
        event_type="auth.logout",
        target_type="session",
        target_id=auth.session.id,
        actor_user_id=auth.user.id,
    )
    response.delete_cookie(key=request.app.state.settings.session_cookie_name, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=CurrentUserResponse)
def me(db: DatabaseSession, auth: AuthContext = Depends(current_auth)) -> CurrentUserResponse:
    """Return current identity and its stable per-session CSRF token."""

    csrf_token = derive_csrf_token(auth.session_token)
    return _current_user_response(db, auth, csrf_token)
