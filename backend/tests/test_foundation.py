from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from threading import Event, Lock

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import event, select, text
from sqlalchemy.engine import make_url

from app.access import AccessDenied, authorize_participant_data_read
from app.api import patient as patient_api
from app.db import DatabaseSession, assert_safe_test_database_url
from app.models import (
    AuditEvent,
    ConsentRecord,
    ConsentStatus,
    Enrollment,
    EnrollmentStatus,
    Invitation,
    Membership,
    MembershipRole,
    Session,
    Study,
    User,
)
from app.security import verify_password

from .conftest import (
    ORIGIN,
    PASSWORD,
    _schema_url,
    create_invitation,
    create_participant,
    create_study,
    create_user,
    grant_admin,
    grant_researcher,
    login,
)


def _authenticated_worker_headers(client, app, email: str) -> dict[str, str]:
    headers = login(client, email)
    cookie_name = app.state.settings.session_cookie_name
    session_cookie = client.cookies.get(cookie_name)
    assert session_cookie is not None
    return {**headers, "Cookie": f"{cookie_name}={session_cookie}"}


async def _run_patient_mutation_race(
    app,
    *,
    headers: dict[str, str],
    first_path: str,
    first_payload: dict[str, object],
    second_path: str,
    second_payload: dict[str, object],
    first_read: Event,
    release_first: Event,
    second_attempted: Event,
    second_acquired: Event,
) -> tuple[httpx.Response, httpx.Response]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        first_request = asyncio.create_task(
            client.post(first_path, headers=headers, json=first_payload)
        )
        second_request: asyncio.Task[httpx.Response] | None = None
        try:
            assert await asyncio.to_thread(first_read.wait, 5)
            second_request = asyncio.create_task(
                client.post(second_path, headers=headers, json=second_payload)
            )
            assert await asyncio.to_thread(second_attempted.wait, 5)
            assert not await asyncio.to_thread(second_acquired.wait, 0.25)
        finally:
            release_first.set()
            tasks = [first_request]
            if second_request is not None:
                tasks.append(second_request)
            await asyncio.gather(*tasks, return_exceptions=True)

        assert second_request is not None
        return first_request.result(), second_request.result()


def _pause_first_patient_mutation_after_latest_consent(
    monkeypatch, enrollment_id
) -> tuple[Event, Event, Event, Event]:
    """Pause one mutation after its consent read and observe a second row-lock attempt."""

    original_latest_consent = patient_api.latest_consent
    original_get_owned_enrollment = patient_api.get_owned_enrollment
    first_read = Event()
    release_first = Event()
    second_attempted = Event()
    second_acquired_enrollment = Event()
    state_lock = Lock()
    first_call_seen = False

    def paused_latest_consent(db, requested_enrollment_id):
        nonlocal first_call_seen
        consent = original_latest_consent(db, requested_enrollment_id)
        pause = False
        if requested_enrollment_id == enrollment_id:
            with state_lock:
                if not first_call_seen:
                    first_call_seen = True
                    pause = True
            if pause:
                first_read.set()
                if not release_first.wait(timeout=5):
                    raise RuntimeError("timed out waiting to resume first patient mutation")
        return consent

    def tracked_get_owned_enrollment(db, user, requested_enrollment_id, *args, **kwargs):
        is_second_request = requested_enrollment_id == enrollment_id and first_read.is_set()
        if is_second_request:
            second_attempted.set()
        enrollment = original_get_owned_enrollment(
            db, user, requested_enrollment_id, *args, **kwargs
        )
        if is_second_request:
            second_acquired_enrollment.set()
        return enrollment

    monkeypatch.setattr(patient_api, "latest_consent", paused_latest_consent)
    monkeypatch.setattr(patient_api, "get_owned_enrollment", tracked_get_owned_enrollment)
    return first_read, release_first, second_attempted, second_acquired_enrollment


def test_test_database_guard_rejects_an_ordinary_database_url() -> None:
    with pytest.raises(RuntimeError, match="fitbit_test_"):
        assert_safe_test_database_url("postgresql+psycopg://localhost/fieldwork")


def test_schema_url_preserves_test_database_credentials() -> None:
    serialized = _schema_url(
        "postgresql+psycopg://fieldwork:placeholder-password@localhost/fitbit_test_fieldwork",
        "private_schema",
    )
    parsed = make_url(serialized)
    assert parsed.password == "placeholder-password"
    assert parsed.query["options"] == "-csearch_path=private_schema"


def test_alembic_metadata_check_matches_the_migrated_schema(app, monkeypatch) -> None:
    """Keep model indexes synchronized with the schema authored by migrations."""

    from alembic.config import Config

    from alembic import command

    from .conftest import BACKEND_ROOT

    monkeypatch.setenv("DATABASE_URL", app.state.settings.database_url)
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    command.check(config)


def test_stage3_synthetic_lineage_migration_backfills_existing_uploads(app, monkeypatch) -> None:
    """Rows ingested before the classification column remain explicitly synthetic."""

    from alembic.config import Config

    from alembic import command

    from .conftest import BACKEND_ROOT

    with app.state.session_factory() as db:
        study = create_study(db, "MIGRATESYNTHETIC")
        patient = create_user(db, "migration-synthetic@example.test")
        participant, _ = create_participant(db, patient, study, code="P-MIGRATESYNTHETIC")
        participant_id = participant.id
        db.commit()

    monkeypatch.setenv("DATABASE_URL", app.state.settings.database_url)
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    command.downgrade(config, "20260919_0007")
    raw_id = uuid.uuid4()
    with app.state.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO raw_contributions "
                "(id, participant_id, kind, content_digest, relative_path, source_label, "
                "parser_version) "
                "VALUES (:id, :participant_id, 'upload', :digest, :path, :label, :parser_version)"
            ),
            {
                "id": raw_id,
                "participant_id": participant_id,
                "digest": "a" * 64,
                "path": "raw/migration-fixture.zip",
                "label": "migration-fixture",
                "parser_version": "fitbit-research-export/v1",
            },
        )
    command.upgrade(config, "head")
    with app.state.engine.connect() as connection:
        is_synthetic = connection.scalar(
            text("SELECT is_synthetic FROM raw_contributions WHERE id = :id"), {"id": raw_id}
        )
    assert is_synthetic is True


def test_health_is_available_without_authentication(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "fieldwork-api"}


def test_function_scoped_database_session_commits_before_asgi_response(app) -> None:
    events: list[str] = []

    @app.post("/_test/commit-order")
    def commit_order(db: DatabaseSession) -> dict[str, bool]:
        db.execute(text("SELECT 1"))
        return {"ok": True}

    def record_commit(*_) -> None:
        events.append("transaction_commit")

    event.listen(app.state.engine, "commit", record_commit)
    request_sent = False

    async def receive() -> dict:
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        events.append(message["type"])

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/_test/commit-order",
        "raw_path": b"/_test/commit-order",
        "query_string": b"",
        "headers": [(b"origin", ORIGIN.encode())],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    try:
        asyncio.run(app(scope, receive, send))
    finally:
        event.remove(app.state.engine, "commit", record_commit)

    assert "transaction_commit" in events, events
    assert events.index("transaction_commit") < events.index("http.response.start")


def test_authenticated_route_reuses_one_function_scoped_database_session(app, client) -> None:
    with app.state.session_factory() as session:
        create_user(session, "one-session@example.test")
        session.commit()
    login(client, "one-session@example.test")

    original_factory = app.state.session_factory
    session_creations = 0

    def tracked_factory():
        nonlocal session_creations
        session_creations += 1
        return original_factory()

    app.state.session_factory = tracked_factory
    try:
        response = client.get("/api/auth/me")
    finally:
        app.state.session_factory = original_factory

    assert response.status_code == 200
    assert session_creations == 1


def test_production_settings_reject_insecure_or_demo_configuration() -> None:
    from app.config import Settings

    secure_values = {
        "app_env": "production",
        "database_url": "postgresql+psycopg://fieldwork@db.example/fieldwork",
        "allowed_origins": ["https://fieldwork.example"],
        "public_web_origin": "https://fieldwork.example",
    }
    assert Settings(**secure_values).cookie_secure is True
    with pytest.raises(ValidationError, match="demo_mode"):
        Settings(**secure_values, demo_mode=True)
    with pytest.raises(ValidationError, match="Secure"):
        Settings(**secure_values, cookie_secure=False)


def test_invitation_acceptance_is_expiring_single_use_and_never_audits_raw_token(
    app, client
) -> None:
    raw_token = "accept-me-once"
    with app.state.session_factory() as session:
        study = create_study(session, "ONE")
        invitation = create_invitation(
            session,
            email="participant-one@example.test",
            role=MembershipRole.PATIENT,
            study=study,
            token=raw_token,
        )
        invitation_id = invitation.id
        session.commit()

    accepted = client.post(
        "/api/invitations/accept",
        headers={"Origin": ORIGIN},
        json={"token": raw_token, "password": PASSWORD},
    )
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["email"] == "participant-one@example.test"
    assert accepted.json()["participant_code"].startswith("P-")

    duplicate = client.post(
        "/api/invitations/accept",
        headers={"Origin": ORIGIN},
        json={"token": raw_token, "password": PASSWORD},
    )
    assert duplicate.status_code == 409

    with app.state.session_factory() as session:
        invitation = session.get(Invitation, invitation_id)
        assert invitation is not None
        assert invitation.accepted_at is not None
        assert invitation.token_hash != raw_token
        audit_values = list(session.scalars(select(AuditEvent.details)))
        assert all(raw_token not in str(value) for value in audit_values)

        expired_token = "already-expired"
        existing_study = session.get(Study, invitation.study_id)
        assert existing_study is not None
        create_invitation(
            session,
            email="participant-expired@example.test",
            role=MembershipRole.PATIENT,
            study=existing_study,
            token=expired_token,
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        session.commit()

    expired = client.post(
        "/api/invitations/accept",
        headers={"Origin": ORIGIN},
        json={"token": "already-expired", "password": PASSWORD},
    )
    assert expired.status_code == 410


def test_login_logout_expiry_and_inactive_users_are_denied(app, client) -> None:
    with app.state.session_factory() as session:
        user = create_user(session, "active@example.test")
        create_user(session, "inactive@example.test", active=False)
        user_id = user.id
        session.commit()

    wrong_password = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": "active@example.test", "password": "wrong"},
    )
    assert wrong_password.status_code == 401

    inactive_login = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": "inactive@example.test", "password": PASSWORD},
    )
    assert inactive_login.status_code == 403

    headers = login(client, "active@example.test")
    assert client.get("/api/auth/me").status_code == 200

    with app.state.session_factory() as session:
        session_row = session.scalar(select(Session).where(Session.user_id == user_id))
        assert session_row is not None
        session_row.created_at = datetime.now(UTC) - timedelta(hours=2)
        session_row.expires_at = datetime.now(UTC) - timedelta(hours=1)
        session.commit()

    assert client.get("/api/auth/me").status_code == 401

    headers = login(client, "active@example.test")
    logout = client.post("/api/auth/logout", headers=headers)
    assert logout.status_code == 204
    assert client.get("/api/auth/me").status_code == 401

    headers = login(client, "active@example.test")
    with app.state.session_factory() as session:
        session.get(type(user), user_id).is_active = False
        session.commit()
    assert client.get("/api/auth/me").status_code == 401


def test_login_and_me_advertise_patient_capability_and_only_active_study_roles(app, client) -> None:
    with app.state.session_factory() as session:
        active_study = create_study(session, "ACTIVE")
        inactive_study = create_study(session, "INACTIVE", active=False)
        user = create_user(session, "patient-and-staff@example.test")
        _, enrollment = create_participant(session, user, active_study, code="P-WITHDRAWN")
        enrollment.status = EnrollmentStatus.WITHDRAWN
        enrollment.sharing_enabled = False
        enrollment.withdrawn_at = datetime.now(UTC)
        participant_id = enrollment.participant_id
        grant_admin(session, user)
        grant_researcher(session, user, active_study)
        grant_researcher(session, user, inactive_study)
        session.commit()

    login_response = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": "patient-and-staff@example.test", "password": PASSWORD},
    )
    assert login_response.status_code == 200, login_response.text
    assert login_response.json()["participant_id"] == str(participant_id)
    assert {
        (assignment["role"], assignment["study_id"])
        for assignment in login_response.json()["roles"]
    } == {
        ("admin", None),
        ("patient", None),
        ("researcher", str(active_study.id)),
    }

    current = client.get("/api/auth/me")
    assert current.status_code == 200
    assert current.json()["participant_id"] == str(participant_id)
    assert {
        (assignment["role"], assignment["study_id"]) for assignment in current.json()["roles"]
    } == {
        ("admin", None),
        ("patient", None),
        ("researcher", str(active_study.id)),
    }


def test_existing_account_invites_require_proof_and_preserve_password_without_new_session(
    app, client
) -> None:
    first_token = "existing-account-first-study"
    second_token = "existing-account-second-study"
    with app.state.session_factory() as session:
        existing_user = create_user(session, "multi-study@example.test")
        existing_password_hash = existing_user.password_hash
        study_one = create_study(session, "EXISTING-ONE")
        study_two = create_study(session, "EXISTING-TWO")
        create_invitation(
            session,
            email=existing_user.email,
            role=MembershipRole.RESEARCHER,
            study=study_one,
            token=first_token,
        )
        create_invitation(
            session,
            email=existing_user.email,
            role=MembershipRole.RESEARCHER,
            study=study_two,
            token=second_token,
        )
        session.commit()

    no_proof = client.post(
        "/api/invitations/accept",
        headers={"Origin": ORIGIN},
        json={"token": first_token},
    )
    assert no_proof.status_code == 401

    accepted = client.post(
        "/api/invitations/accept",
        headers={"Origin": ORIGIN},
        json={"token": first_token, "password": PASSWORD},
    )
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["account_created"] is False
    assert accepted.json()["requires_login"] is True
    assert "set-cookie" not in accepted.headers
    with app.state.session_factory() as session:
        existing_user = session.scalar(
            select(type(existing_user)).where(
                type(existing_user).email == "multi-study@example.test"
            )
        )
        assert existing_user is not None
        assert existing_user.password_hash == existing_password_hash
        assert verify_password(existing_user.password_hash, PASSWORD)
        assert (
            session.scalar(select(Membership).where(Membership.study_id == study_one.id))
            is not None
        )

    headers = login(client, "multi-study@example.test")
    authenticated_without_csrf = client.post(
        "/api/invitations/accept",
        headers={"Origin": ORIGIN},
        json={"token": second_token},
    )
    assert authenticated_without_csrf.status_code == 403
    accepted_while_authenticated = client.post(
        "/api/invitations/accept",
        headers=headers,
        json={"token": second_token},
    )
    assert accepted_while_authenticated.status_code == 201, accepted_while_authenticated.text
    assert accepted_while_authenticated.json()["account_created"] is False
    assert accepted_while_authenticated.json()["requires_login"] is False
    with app.state.session_factory() as session:
        assert (
            session.scalar(select(Membership).where(Membership.study_id == study_two.id))
            is not None
        )


def test_origin_and_csrf_protect_login_and_authenticated_writes(app, client) -> None:
    with app.state.session_factory() as session:
        admin = create_user(session, "admin@example.test")
        grant_admin(session, admin)
        session.commit()

    absent_origin = client.post(
        "/api/auth/login", json={"email": "admin@example.test", "password": PASSWORD}
    )
    assert absent_origin.status_code == 403
    foreign_origin = client.post(
        "/api/auth/login",
        headers={"Origin": "https://attacker.example"},
        json={"email": "admin@example.test", "password": PASSWORD},
    )
    assert foreign_origin.status_code == 403

    headers = login(client, "admin@example.test")
    first_me = client.get("/api/auth/me")
    second_me = client.get("/api/auth/me")
    assert first_me.status_code == 200
    assert second_me.status_code == 200
    assert (
        first_me.json()["csrf_token"] == second_me.json()["csrf_token"] == headers["X-CSRF-Token"]
    )
    no_csrf = client.post(
        "/api/admin/studies", headers={"Origin": ORIGIN}, json={"code": "SAFE", "name": "Safe"}
    )
    assert no_csrf.status_code == 403
    wrong_origin = client.post(
        "/api/admin/studies",
        headers={"Origin": "https://attacker.example", "X-CSRF-Token": headers["X-CSRF-Token"]},
        json={"code": "SAFE", "name": "Safe"},
    )
    assert wrong_origin.status_code == 403
    allowed = client.post(
        "/api/admin/studies", headers=headers, json={"code": "SAFE", "name": "Safe"}
    )
    assert allowed.status_code == 201, allowed.text


def test_admin_invitation_returns_plaintext_once_and_listing_excludes_it(app, client) -> None:
    with app.state.session_factory() as session:
        admin = create_user(session, "invitation-admin@example.test")
        study = create_study(session, "INVITE")
        grant_admin(session, admin)
        session.commit()

    headers = login(client, "invitation-admin@example.test")
    created = client.post(
        "/api/admin/invitations",
        headers=headers,
        json={
            "email": "new-participant@example.test",
            "role": "patient",
            "study_id": str(study.id),
        },
    )
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    assert token in created.json()["acceptance_url"]

    listed = client.get("/api/admin/invitations")
    assert listed.status_code == 200
    assert "token" not in listed.json()[0]

    with app.state.session_factory() as session:
        invitation = session.get(Invitation, created.json()["id"])
        assert invitation is not None
        assert invitation.token_hash != token
        audit_details = list(session.scalars(select(AuditEvent.details)))
        assert all(token not in str(details) for details in audit_details)


def test_admin_can_revoke_pending_invitation_without_revoking_accepted_access(app, client) -> None:
    with app.state.session_factory() as session:
        admin = create_user(session, "revoke-admin@example.test")
        study = create_study(session, "REVOKE")
        grant_admin(session, admin)
        session.commit()

    admin_headers = login(client, "revoke-admin@example.test")
    pending = client.post(
        "/api/admin/invitations",
        headers=admin_headers,
        json={"email": "revoked@example.test", "role": "patient", "study_id": str(study.id)},
    )
    assert pending.status_code == 201, pending.text
    pending_id = pending.json()["id"]
    pending_token = pending.json()["token"]

    revoked = client.post(f"/api/admin/invitations/{pending_id}/revoke", headers=admin_headers)
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["revoked_at"] is not None

    listed = client.get("/api/admin/invitations")
    assert listed.status_code == 200
    listed_pending = next(item for item in listed.json() if item["id"] == pending_id)
    assert datetime.fromisoformat(listed_pending["revoked_at"]) == datetime.fromisoformat(
        revoked.json()["revoked_at"]
    )
    assert "token" not in listed_pending

    rejected_acceptance = client.post(
        "/api/invitations/accept",
        headers={"Origin": ORIGIN},
        json={"token": pending_token, "password": PASSWORD},
    )
    assert rejected_acceptance.status_code == 410

    accepted = client.post(
        "/api/admin/invitations",
        headers=admin_headers,
        json={"email": "accepted@example.test", "role": "patient", "study_id": str(study.id)},
    )
    assert accepted.status_code == 201, accepted.text
    accepted_id = accepted.json()["id"]
    accepted_token = accepted.json()["token"]
    client.cookies.clear()
    accepted_response = client.post(
        "/api/invitations/accept",
        headers={"Origin": ORIGIN},
        json={"token": accepted_token, "password": PASSWORD},
    )
    assert accepted_response.status_code == 201, accepted_response.text

    admin_headers = login(client, "revoke-admin@example.test")
    accepted_conflict = client.post(
        f"/api/admin/invitations/{accepted_id}/revoke", headers=admin_headers
    )
    assert accepted_conflict.status_code == 409

    with app.state.session_factory() as session:
        invitation = session.get(Invitation, pending_id)
        assert invitation is not None
        assert invitation.accepted_at is None
        assert invitation.revoked_at is not None
        event_types = set(session.scalars(select(AuditEvent.event_type)))
        assert "invitation.revoked" in event_types
        audit_details = list(session.scalars(select(AuditEvent.details)))
        assert all(pending_token not in str(details) for details in audit_details)
        assert all(accepted_token not in str(details) for details in audit_details)


def test_access_requires_patient_ownership_or_active_consented_study_scope(app) -> None:
    with app.state.session_factory() as session:
        study_one = create_study(session, "ONE")
        study_two = create_study(session, "TWO")
        study_three = create_study(session, "THREE")
        owner = create_user(session, "owner@example.test")
        other_patient = create_user(session, "other@example.test")
        researcher_one = create_user(session, "researcher-one@example.test")
        researcher_two = create_user(session, "researcher-two@example.test")
        multi_study_researcher = create_user(session, "researcher-multi@example.test")
        admin = create_user(session, "admin-only@example.test")
        owner_participant, owner_enrollment = create_participant(
            session, owner, study_one, code="P-OWNER"
        )
        second_enrollment = Enrollment(
            participant_id=owner_participant.id,
            study_id=study_two.id,
            status=EnrollmentStatus.ACTIVE,
            is_eligible=True,
            sharing_enabled=True,
        )
        session.add(second_enrollment)
        session.flush()
        session.add(
            ConsentRecord(
                enrollment_id=second_enrollment.id,
                revision=1,
                document_version="demo-nonproduction-v1",
                status="granted",
            )
        )
        create_participant(session, other_patient, study_one, code="P-OTHER")
        grant_researcher(session, researcher_one, study_one)
        grant_researcher(session, researcher_two, study_three)
        grant_researcher(session, multi_study_researcher, study_one)
        grant_researcher(session, multi_study_researcher, study_two)
        grant_admin(session, admin)
        session.commit()

        assert (
            authorize_participant_data_read(session, owner, owner_participant.id).participant_id
            == owner_participant.id
        )
        assert (
            authorize_participant_data_read(
                session, researcher_one, owner_participant.id, study_id=study_one.id
            ).study_id
            == study_one.id
        )
        with pytest.raises(AccessDenied):
            authorize_participant_data_read(
                session, researcher_one, owner_participant.id, study_id=study_two.id
            )
        assert (
            authorize_participant_data_read(
                session, multi_study_researcher, owner_participant.id, study_id=study_two.id
            ).study_id
            == study_two.id
        )
        for denied_user in (other_patient, researcher_two, admin):
            with pytest.raises(AccessDenied):
                authorize_participant_data_read(session, denied_user, owner_participant.id)

        study_one.is_active = False
        session.commit()
        with pytest.raises(AccessDenied):
            authorize_participant_data_read(
                session, researcher_one, owner_participant.id, study_id=study_one.id
            )
        assert (
            authorize_participant_data_read(
                session, multi_study_researcher, owner_participant.id
            ).study_id
            == study_two.id
        )

        owner_enrollment.status = EnrollmentStatus.WITHDRAWN
        owner_enrollment.sharing_enabled = False
        owner_enrollment.withdrawn_at = datetime.now(UTC)
        session.add(
            ConsentRecord.withdrawal_for(owner_enrollment, document_version="demo-nonproduction-v1")
        )
        session.commit()

        assert (
            authorize_participant_data_read(session, owner, owner_participant.id).participant_id
            == owner_participant.id
        )
        with pytest.raises(AccessDenied):
            authorize_participant_data_read(session, researcher_one, owner_participant.id)


@pytest.mark.parametrize(
    "failed_predicate",
    [
        "inactive_researcher_membership",
        "ineligible_enrollment",
        "missing_consent",
        "latest_withdrawn_consent",
        "sharing_disabled",
    ],
)
def test_research_data_read_requires_every_independent_consent_predicate(
    app, failed_predicate: str
) -> None:
    with app.state.session_factory() as session:
        study = create_study(session, "PREDICATE")
        owner = create_user(session, f"owner-{failed_predicate}@example.test")
        researcher = create_user(session, f"researcher-{failed_predicate}@example.test")
        participant, enrollment = create_participant(
            session,
            owner,
            study,
            code=f"P-{failed_predicate.upper()}",
            eligible=failed_predicate != "ineligible_enrollment",
            sharing=failed_predicate != "sharing_disabled",
            consented=failed_predicate != "missing_consent",
        )
        membership = grant_researcher(session, researcher, study)
        if failed_predicate == "inactive_researcher_membership":
            membership.is_active = False
        if failed_predicate == "latest_withdrawn_consent":
            session.add(
                ConsentRecord(
                    enrollment_id=enrollment.id,
                    revision=2,
                    document_version="demo-nonproduction-v1",
                    status=ConsentStatus.WITHDRAWN,
                )
            )
        session.commit()

        with pytest.raises(AccessDenied):
            authorize_participant_data_read(session, researcher, participant.id, study_id=study.id)


def test_patient_consent_sharing_and_withdrawal_stop_research_sharing(
    demo_app, demo_client
) -> None:
    with demo_app.state.session_factory() as session:
        study = create_study(session, "CONSENT")
        patient = create_user(session, "patient@example.test")
        participant, enrollment = create_participant(
            session,
            patient,
            study,
            code="P-CONSENT",
            status=EnrollmentStatus.PENDING_CONSENT,
            sharing=False,
            consented=False,
        )
        researcher = create_user(session, "researcher@example.test")
        grant_researcher(session, researcher, study)
        enrollment_id = enrollment.id
        participant_id = participant.id
        session.commit()

    headers = login(demo_client, "patient@example.test")
    participation = demo_client.get("/api/patient/participation")
    assert participation.status_code == 200
    assert participation.json()[0]["status"] == "pending_consent"

    consent = demo_client.post(
        f"/api/patient/enrollments/{enrollment_id}/consent",
        headers=headers,
        json={"document_version": "demo-nonproduction-v1"},
    )
    assert consent.status_code == 200, consent.text
    enabled = demo_client.post(
        f"/api/patient/enrollments/{enrollment_id}/sharing",
        headers=headers,
        json={"enabled": True},
    )
    assert enabled.status_code == 200, enabled.text

    with demo_app.state.session_factory() as session:
        researcher = session.scalar(
            select(Membership).where(Membership.role == MembershipRole.RESEARCHER)
        ).user
        assert (
            authorize_participant_data_read(session, researcher, participant_id).study_id
            is not None
        )

    withdrawn = demo_client.post(
        f"/api/patient/enrollments/{enrollment_id}/withdraw", headers=headers
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["sharing_enabled"] is False

    with demo_app.state.session_factory() as session:
        enrollment = session.get(Enrollment, enrollment_id)
        assert enrollment is not None
        assert enrollment.status == EnrollmentStatus.WITHDRAWN
        assert enrollment.sharing_enabled is False
        assert (
            session.scalar(
                select(ConsentRecord)
                .where(ConsentRecord.enrollment_id == enrollment_id)
                .order_by(ConsentRecord.revision.desc())
            ).status.value
            == "withdrawn"
        )
        researcher = session.scalar(
            select(Membership).where(Membership.role == MembershipRole.RESEARCHER)
        ).user
        with pytest.raises(AccessDenied):
            authorize_participant_data_read(session, researcher, participant_id)


def test_consent_grant_is_demo_only_and_uses_a_fixed_nonproduction_version(
    app, client, demo_app, demo_client
) -> None:
    with app.state.session_factory() as session:
        study = create_study(session, "DEMO-CONSENT")
        patient = create_user(session, "demo-consent@example.test")
        _, enrollment = create_participant(
            session,
            patient,
            study,
            code="P-DEMO-CONSENT",
            status=EnrollmentStatus.PENDING_CONSENT,
            sharing=False,
            consented=False,
        )
        enrollment_id = enrollment.id
        session.commit()

    non_demo_headers = login(client, "demo-consent@example.test")
    non_demo_participation = client.get("/api/patient/participation")
    assert non_demo_participation.status_code == 200
    assert non_demo_participation.json()[0]["demo_consent_available"] is False
    assert non_demo_participation.json()[0]["consent_notice"] == (
        "Synthetic demonstration only; not institutional consent or evidence of study approval."
    )
    non_demo_grant = client.post(
        f"/api/patient/enrollments/{enrollment_id}/consent",
        headers=non_demo_headers,
        json={"document_version": "demo-nonproduction-v1"},
    )
    assert non_demo_grant.status_code == 403

    demo_headers = login(demo_client, "demo-consent@example.test")
    demo_participation = demo_client.get("/api/patient/participation")
    assert demo_participation.status_code == 200
    assert demo_participation.json()[0]["demo_consent_available"] is True
    assert demo_participation.json()[0]["consent_notice"] == (
        "Synthetic demonstration only; not institutional consent or evidence of study approval."
    )
    unsupported_version = demo_client.post(
        f"/api/patient/enrollments/{enrollment_id}/consent",
        headers=demo_headers,
        json={"document_version": "institutional-approved-v1"},
    )
    assert unsupported_version.status_code == 422
    granted = demo_client.post(
        f"/api/patient/enrollments/{enrollment_id}/consent",
        headers=demo_headers,
        json={"document_version": "demo-nonproduction-v1"},
    )
    assert granted.status_code == 200, granted.text
    assert granted.json()["consent_document_version"] == "demo-nonproduction-v1"

    with app.state.session_factory() as session:
        record = session.scalar(
            select(ConsentRecord)
            .where(ConsentRecord.enrollment_id == enrollment_id)
            .order_by(ConsentRecord.revision.desc())
        )
        assert record is not None
        assert record.document_version == "demo-nonproduction-v1"


def test_concurrent_withdrawal_serializes_a_consent_grant(
    demo_app, demo_client, monkeypatch
) -> None:
    with demo_app.state.session_factory() as session:
        study = create_study(session, "WITHDRAW-RACE")
        patient = create_user(session, "withdraw-race@example.test")
        _, enrollment = create_participant(
            session,
            patient,
            study,
            code="P-WITHDRAW-RACE",
            status=EnrollmentStatus.PENDING_CONSENT,
            sharing=False,
            consented=False,
        )
        enrollment_id = enrollment.id
        session.commit()

    headers = _authenticated_worker_headers(demo_client, demo_app, patient.email)
    first_read, release_first, second_attempted, second_acquired = (
        _pause_first_patient_mutation_after_latest_consent(monkeypatch, enrollment_id)
    )
    withdrawal_response, consent_response = asyncio.run(
        _run_patient_mutation_race(
            demo_app,
            headers=headers,
            first_path=f"/api/patient/enrollments/{enrollment_id}/withdraw",
            first_payload={},
            second_path=f"/api/patient/enrollments/{enrollment_id}/consent",
            second_payload={"document_version": "demo-nonproduction-v1"},
            first_read=first_read,
            release_first=release_first,
            second_attempted=second_attempted,
            second_acquired=second_acquired,
        )
    )
    assert withdrawal_response.status_code == 200
    assert consent_response.status_code == 409
    with demo_app.state.session_factory() as session:
        enrollment = session.get(Enrollment, enrollment_id)
        assert enrollment is not None
        assert enrollment.status == EnrollmentStatus.WITHDRAWN
        assert enrollment.sharing_enabled is False
        records = list(
            session.scalars(
                select(ConsentRecord)
                .where(ConsentRecord.enrollment_id == enrollment_id)
                .order_by(ConsentRecord.revision)
            )
        )
        assert [(record.revision, record.status) for record in records] == [
            (1, ConsentStatus.WITHDRAWN)
        ]


def test_concurrent_sharing_enable_serializes_a_withdrawal(
    demo_app, demo_client, monkeypatch
) -> None:
    with demo_app.state.session_factory() as session:
        study = create_study(session, "SHARING-RACE")
        patient = create_user(session, "sharing-race@example.test")
        _, enrollment = create_participant(
            session,
            patient,
            study,
            code="P-SHARING-RACE",
            sharing=False,
        )
        enrollment_id = enrollment.id
        session.commit()

    headers = _authenticated_worker_headers(demo_client, demo_app, patient.email)
    first_read, release_first, second_attempted, second_acquired = (
        _pause_first_patient_mutation_after_latest_consent(monkeypatch, enrollment_id)
    )
    sharing_response, withdrawal_response = asyncio.run(
        _run_patient_mutation_race(
            demo_app,
            headers=headers,
            first_path=f"/api/patient/enrollments/{enrollment_id}/sharing",
            first_payload={"enabled": True},
            second_path=f"/api/patient/enrollments/{enrollment_id}/withdraw",
            second_payload={},
            first_read=first_read,
            release_first=release_first,
            second_attempted=second_attempted,
            second_acquired=second_acquired,
        )
    )
    assert sharing_response.status_code == 200
    assert withdrawal_response.status_code == 200
    assert withdrawal_response.json()["status"] == "withdrawn"
    assert withdrawal_response.json()["sharing_enabled"] is False
    with demo_app.state.session_factory() as session:
        enrollment = session.get(Enrollment, enrollment_id)
        assert enrollment is not None
        assert enrollment.status == EnrollmentStatus.WITHDRAWN
        assert enrollment.sharing_enabled is False
        records = list(
            session.scalars(
                select(ConsentRecord)
                .where(ConsentRecord.enrollment_id == enrollment_id)
                .order_by(ConsentRecord.revision)
            )
        )
        assert [(record.revision, record.status) for record in records] == [
            (1, ConsentStatus.GRANTED),
            (2, ConsentStatus.WITHDRAWN),
        ]


def test_concurrent_consent_grants_allocate_distinct_revisions(
    demo_app, demo_client, monkeypatch
) -> None:
    with demo_app.state.session_factory() as session:
        study = create_study(session, "CONSENT-RACE")
        patient = create_user(session, "consent-race@example.test")
        _, enrollment = create_participant(
            session,
            patient,
            study,
            code="P-CONSENT-RACE",
            status=EnrollmentStatus.PENDING_CONSENT,
            sharing=False,
            consented=False,
        )
        enrollment_id = enrollment.id
        session.commit()

    headers = _authenticated_worker_headers(demo_client, demo_app, patient.email)
    first_read, release_first, second_attempted, second_acquired = (
        _pause_first_patient_mutation_after_latest_consent(monkeypatch, enrollment_id)
    )
    first_response, second_response = asyncio.run(
        _run_patient_mutation_race(
            demo_app,
            headers=headers,
            first_path=f"/api/patient/enrollments/{enrollment_id}/consent",
            first_payload={"document_version": "demo-nonproduction-v1"},
            second_path=f"/api/patient/enrollments/{enrollment_id}/consent",
            second_payload={"document_version": "demo-nonproduction-v1"},
            first_read=first_read,
            release_first=release_first,
            second_attempted=second_attempted,
            second_acquired=second_acquired,
        )
    )
    assert first_response.status_code == 200
    assert second_response.status_code == 200
    with demo_app.state.session_factory() as session:
        records = list(
            session.scalars(
                select(ConsentRecord)
                .where(ConsentRecord.enrollment_id == enrollment_id)
                .order_by(ConsentRecord.revision)
            )
        )
        assert [(record.revision, record.status) for record in records] == [
            (1, ConsentStatus.GRANTED),
            (2, ConsentStatus.GRANTED),
        ]


def test_concurrent_withdrawals_are_idempotent(demo_app, demo_client, monkeypatch) -> None:
    with demo_app.state.session_factory() as session:
        study = create_study(session, "IDEMPOTENT-WITHDRAW")
        patient = create_user(session, "idempotent-withdraw@example.test")
        _, enrollment = create_participant(
            session,
            patient,
            study,
            code="P-IDEMPOTENT-WITHDRAW",
        )
        enrollment_id = enrollment.id
        session.commit()

    headers = _authenticated_worker_headers(demo_client, demo_app, patient.email)
    first_read, release_first, second_attempted, second_acquired = (
        _pause_first_patient_mutation_after_latest_consent(monkeypatch, enrollment_id)
    )
    first_response, second_response = asyncio.run(
        _run_patient_mutation_race(
            demo_app,
            headers=headers,
            first_path=f"/api/patient/enrollments/{enrollment_id}/withdraw",
            first_payload={},
            second_path=f"/api/patient/enrollments/{enrollment_id}/withdraw",
            second_payload={},
            first_read=first_read,
            release_first=release_first,
            second_attempted=second_attempted,
            second_acquired=second_acquired,
        )
    )
    assert first_response.status_code == 200
    assert second_response.status_code == 200
    with demo_app.state.session_factory() as session:
        enrollment = session.get(Enrollment, enrollment_id)
        assert enrollment is not None
        assert enrollment.status == EnrollmentStatus.WITHDRAWN
        assert enrollment.sharing_enabled is False
        records = list(
            session.scalars(
                select(ConsentRecord)
                .where(ConsentRecord.enrollment_id == enrollment_id)
                .order_by(ConsentRecord.revision)
            )
        )
        assert [(record.revision, record.status) for record in records] == [
            (1, ConsentStatus.GRANTED),
            (2, ConsentStatus.WITHDRAWN),
        ]
        withdrawals = list(
            session.scalars(
                select(AuditEvent).where(AuditEvent.event_type == "participation.withdrawn")
            )
        )
        assert len(withdrawals) == 1


def test_admin_membership_management_cannot_be_used_by_researchers_to_expand_scope(
    app, client
) -> None:
    with app.state.session_factory() as session:
        admin = create_user(session, "role-admin@example.test")
        researcher = create_user(session, "role-researcher@example.test")
        recipient = create_user(session, "role-recipient@example.test")
        study = create_study(session, "ROLES")
        grant_admin(session, admin)
        grant_researcher(session, researcher, study)
        recipient_id = recipient.id
        study_id = study.id
        session.commit()

    researcher_headers = login(client, "role-researcher@example.test")
    denied = client.post(
        "/api/admin/memberships",
        headers=researcher_headers,
        json={"user_id": str(recipient_id), "study_id": str(study_id), "role": "researcher"},
    )
    assert denied.status_code == 403

    admin_headers = login(client, "role-admin@example.test")
    invalid_global_researcher = client.post(
        "/api/admin/memberships",
        headers=admin_headers,
        json={"user_id": str(recipient_id), "role": "researcher"},
    )
    assert invalid_global_researcher.status_code == 422
    created = client.post(
        "/api/admin/memberships",
        headers=admin_headers,
        json={"user_id": str(recipient_id), "study_id": str(study_id), "role": "researcher"},
    )
    assert created.status_code == 201, created.text


def test_explicit_demo_bootstrap_is_idempotent_and_refuses_non_demo_mode(app) -> None:
    from app.cli import bootstrap_demo
    from app.config import Settings

    with pytest.raises(ValueError, match="DEMO_MODE"):
        bootstrap_demo(app.state.settings, password="fieldwork-demo-only")

    demo_settings = Settings(
        database_url=app.state.settings.database_url,
        app_env="test",
        allowed_origins=[ORIGIN],
        public_web_origin=ORIGIN,
        cookie_secure=False,
        demo_mode=True,
    )
    bootstrap_demo(
        demo_settings,
        password="fieldwork-demo-only",
        participant_count=2,
        raw_participant_count=0,
    )
    bootstrap_demo(
        demo_settings,
        password="fieldwork-demo-only",
        participant_count=2,
        raw_participant_count=0,
    )

    with app.state.session_factory() as session:
        assert session.scalar(select(Study).where(Study.code == "DEMO")) is not None
        assert len(list(session.scalars(select(User)))) == 6
        assert (
            session.scalar(select(Membership).where(Membership.role == MembershipRole.ADMIN))
            is not None
        )
        assert (
            session.scalar(select(Membership).where(Membership.role == MembershipRole.RESEARCHER))
            is not None
        )
        assert (
            session.scalar(select(Enrollment).where(Enrollment.sharing_enabled.is_(True)))
            is not None
        )
