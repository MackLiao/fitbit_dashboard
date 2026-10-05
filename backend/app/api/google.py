"""Session-bound connection flow. The browser never receives provider tokens."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.api.contributions import _owned_participant
from app.api.dependencies import AuthContext, csrf_auth, current_auth
from app.db import DatabaseSession
from app.google_connection import (
    GoogleConnectionError,
    decrypt_secret,
    encrypt_secret,
    exchange_and_identify,
    oauth_flow,
)
from app.jobs import cancel_source_jobs, create_source_sync_job
from app.models import (
    DemoSeedMarker,
    GoogleGrant,
    GoogleOAuthAttempt,
    SourceConnection,
    SourceConnectionStatus,
    SourceProvider,
)
from app.publication import PublicationAuthorizationError, assert_collection_authorized
from app.security import hash_token, record_audit

router = APIRouter(prefix="/api/patient/sources/google", tags=["Google connection"])


def require_google(request: Request):
    settings = request.app.state.settings
    if not settings.google_health_enabled or settings.demo_mode:
        raise HTTPException(
            status_code=409, detail="Google connection is not enabled on this installation."
        )
    return settings


@router.post("/authorize")
def authorize(request: Request, db: DatabaseSession, auth: AuthContext = Depends(csrf_auth)):
    settings = require_google(request)
    participant = _owned_participant(db, auth)
    if settings.app_env != "test" and (
        auth.user.email.endswith("@example.test")
        or db.scalar(select(DemoSeedMarker.id).limit(1)) is not None
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "Use a separate non-demo installation and an invited personal "
                "dashboard account for real data."
            ),
        )
    # Read without a lock first; shared lock order is jobs -> collection -> source.
    source = db.scalar(
        select(SourceConnection).where(
            SourceConnection.participant_id == participant.id,
            SourceConnection.provider == SourceProvider.GOOGLE_HEALTH,
        )
    )
    if source:
        cancel_source_jobs(db, source.id)
    try:
        assert_collection_authorized(db, participant.id, real=True)
    except PublicationAuthorizationError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    source = db.scalar(
        select(SourceConnection)
        .where(
            SourceConnection.participant_id == participant.id,
            SourceConnection.provider == SourceProvider.GOOGLE_HEALTH,
        )
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if source is None:
        source = SourceConnection(
            participant_id=participant.id,
            provider=SourceProvider.GOOGLE_HEALTH,
            status=SourceConnectionStatus.DISCONNECTED,
        )
        db.add(source)
        db.flush()
    source.generation = uuid.uuid4()
    source.status = SourceConnectionStatus.DISCONNECTED
    source.next_sync_at = None
    # Reconnection pauses old access immediately. It cannot publish through an
    # earlier generation, even if an HTTP response arrives after this transaction.
    db.execute(delete(GoogleGrant).where(GoogleGrant.source_id == source.id))
    db.execute(delete(GoogleOAuthAttempt).where(GoogleOAuthAttempt.source_id == source.id))
    db.execute(delete(GoogleOAuthAttempt).where(GoogleOAuthAttempt.expires_at < datetime.now(UTC)))
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    flow = oauth_flow(settings, state=state, verifier=verifier)
    url, _ = flow.authorization_url(
        access_type="offline", prompt="consent select_account", include_granted_scopes="false"
    )
    flow.oauth2session.close()
    db.add(
        GoogleOAuthAttempt(
            state_hash=hash_token(state),
            session_id=auth.session.id,
            source_id=source.id,
            generation=source.generation,
            encrypted_verifier=encrypt_secret(settings, state, verifier),
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
    )
    record_audit(
        db,
        event_type="google.authorization_started",
        target_type="source_connection",
        target_id=source.id,
        actor_user_id=auth.user.id,
    )
    return {"authorization_url": url}


@router.get("/callback")
def callback(request: Request, db: DatabaseSession, auth: AuthContext = Depends(current_auth)):
    settings = require_google(request)

    def finish(result: str):
        return RedirectResponse(
            f"{settings.public_web_origin}/patient/contribute?google={result}",
            status_code=303,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    query = request.query_params
    if len(query.getlist("state")) != 1 or len(query["state"]) > 256:
        return finish("expired")
    state = query["state"]
    attempt = db.scalar(
        select(GoogleOAuthAttempt)
        .where(
            GoogleOAuthAttempt.state_hash == hash_token(state),
            GoogleOAuthAttempt.session_id == auth.session.id,
        )
        .with_for_update()
    )
    if not attempt:
        return finish("expired")
    source_id, generation = attempt.source_id, attempt.generation
    expired = attempt.expires_at <= datetime.now(UTC)
    encrypted = attempt.encrypted_verifier
    db.delete(attempt)
    db.commit()  # Consume before network I/O, including denied/malformed callbacks.
    if expired:
        return finish("expired")
    if "error" in query:
        return finish("denied")
    if len(query.getlist("code")) != 1 or not query["code"] or len(query["code"]) > 8192:
        return finish("failed")
    if "iss" in query and query.getlist("iss") != ["https://accounts.google.com"]:
        return finish("failed")
    try:
        participant = _owned_participant(db, auth)
        assert_collection_authorized(db, participant.id, real=True)
        source = db.scalar(
            select(SourceConnection)
            .where(
                SourceConnection.id == source_id,
                SourceConnection.participant_id == participant.id,
            )
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if not source or source.generation != generation:
            return finish("expired")
        db.commit()  # Do not hold authorization locks during Google requests.
        grant = exchange_and_identify(
            settings,
            state=state,
            verifier=decrypt_secret(settings, state, encrypted),
            code=query["code"],
        )
        participant = _owned_participant(db, auth)
        assert_collection_authorized(db, participant.id, real=True)
        # Revalidate the dashboard session after the external round trip.
        from app.security import lookup_active_session

        if lookup_active_session(db, auth.session_token) is None:
            raise GoogleConnectionError("Session expired.")
        source = db.scalar(
            select(SourceConnection)
            .where(
                SourceConnection.id == source_id,
                SourceConnection.participant_id == participant.id,
            )
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if not source or source.generation != generation:
            return finish("expired")
        if source.google_identity_hash and source.google_identity_hash != grant.identity_hash:
            return finish("different_account")
        source.google_identity_hash = grant.identity_hash
        source.status = SourceConnectionStatus.ACTIVE
        source.last_error_code = None
        source.disconnected_at = None
        source.next_sync_at = datetime.now(UTC)
        today = datetime.now(UTC).date()
        db.add(
            GoogleGrant(
                source_id=source.id,
                encrypted_refresh_token=encrypt_secret(
                    settings, str(source.id), grant.refresh_token
                ),
                client_id=settings.google_oauth_client_id,
                scopes=sorted(grant.scopes),
                history_start=today - timedelta(days=settings.google_history_days),
                history_next=today - timedelta(days=1),
                backfill_complete=False,
            )
        )
        create_source_sync_job(db, participant.id, source.id, requested_by_user_id=auth.user.id)
        record_audit(
            db,
            event_type="google.connected",
            target_type="source_connection",
            target_id=source.id,
            actor_user_id=auth.user.id,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        return finish("account_unavailable")
    except (GoogleConnectionError, PublicationAuthorizationError):
        db.rollback()
        return finish("failed")
    return finish("connected")
