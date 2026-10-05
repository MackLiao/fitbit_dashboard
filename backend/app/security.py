"""Password, opaque-session, CSRF, and audit-data primitives."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import joinedload

from app.models import AuditEvent, Session, User

_password_hasher = PasswordHasher()
_SENSITIVE_AUDIT_KEYS = frozenset(
    {"token", "token_hash", "password", "password_hash", "csrf", "email", "name"}
)


@dataclass(frozen=True)
class IssuedSession:
    token: str
    csrf_token: str
    session: Session


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (InvalidHashError, VerifyMismatchError):
        return False


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def derive_csrf_token(session_token: str) -> str:
    """Derive a stable CSRF value from an unreadable, high-entropy session cookie."""

    return hashlib.sha256(f"fieldwork-csrf-v1:{session_token}".encode()).hexdigest()


def issue_session(db: OrmSession, user: User, *, lifetime_minutes: int) -> IssuedSession:
    token = generate_token()
    csrf_token = derive_csrf_token(token)
    now = datetime.now(UTC)
    session = Session(
        user_id=user.id,
        token_hash=hash_token(token),
        csrf_token_hash=hash_token(csrf_token),
        created_at=now,
        expires_at=now + timedelta(minutes=lifetime_minutes),
    )
    db.add(session)
    db.flush()
    return IssuedSession(token=token, csrf_token=csrf_token, session=session)


def lookup_active_session(db: OrmSession, token: str) -> Session | None:
    session = db.scalar(
        select(Session)
        .execution_options(populate_existing=True)
        .options(joinedload(Session.user))
        .where(Session.token_hash == hash_token(token))
    )
    if session is None:
        return None
    now = datetime.now(UTC)
    if (
        session.invalidated_at is not None
        or session.expires_at <= now
        or not session.user.is_active
    ):
        return None
    return session


def validate_csrf(session: Session, supplied_token: str | None) -> bool:
    if not supplied_token:
        return False
    return hmac.compare_digest(session.csrf_token_hash, hash_token(supplied_token))


def invalidate_session(session: Session) -> None:
    session.invalidated_at = datetime.now(UTC)


def safe_audit_details(details: dict[str, Any] | None = None) -> dict[str, Any]:
    """Drop values that could expose an account identifier or secret through audits."""

    sanitized: dict[str, Any] = {}
    for key, value in (details or {}).items():
        if key.lower() in _SENSITIVE_AUDIT_KEYS:
            continue
        if isinstance(value, dict):
            sanitized[key] = safe_audit_details(value)
        elif isinstance(value, list):
            sanitized[key] = [
                safe_audit_details(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            sanitized[key] = value
    return sanitized


def record_audit(
    db: OrmSession,
    *,
    event_type: str,
    target_type: str,
    target_id: object | None,
    actor_user_id: object | None = None,
    study_id: object | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        event_type=event_type,
        target_type=target_type,
        target_id=target_id,
        actor_user_id=actor_user_id,
        study_id=study_id,
        details=safe_audit_details(details),
    )
    db.add(event)
    return event
