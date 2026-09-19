from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.access import AccessDenied, authorize_participant_data_read
from app.db import assert_safe_test_database_url
from app.models import (
    AuditEvent,
    ConsentRecord,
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
    create_invitation,
    create_participant,
    create_study,
    create_user,
    grant_admin,
    grant_researcher,
    login,
)


def test_test_database_guard_rejects_an_ordinary_database_url() -> None:
    with pytest.raises(RuntimeError, match="fitbit_test_"):
        assert_safe_test_database_url("postgresql+psycopg://localhost/fieldwork")


def test_health_is_available_without_authentication(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "fieldwork-api"}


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
                document_version="demo-v1",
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
        session.add(ConsentRecord.withdrawal_for(owner_enrollment, document_version="demo-v1"))
        session.commit()

        assert (
            authorize_participant_data_read(session, owner, owner_participant.id).participant_id
            == owner_participant.id
        )
        with pytest.raises(AccessDenied):
            authorize_participant_data_read(session, researcher_one, owner_participant.id)


def test_patient_consent_sharing_and_withdrawal_stop_research_sharing(app, client) -> None:
    with app.state.session_factory() as session:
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

    headers = login(client, "patient@example.test")
    participation = client.get("/api/patient/participation")
    assert participation.status_code == 200
    assert participation.json()[0]["status"] == "pending_consent"

    consent = client.post(
        f"/api/patient/enrollments/{enrollment_id}/consent",
        headers=headers,
        json={"document_version": "demo-v1"},
    )
    assert consent.status_code == 200, consent.text
    enabled = client.post(
        f"/api/patient/enrollments/{enrollment_id}/sharing",
        headers=headers,
        json={"enabled": True},
    )
    assert enabled.status_code == 200, enabled.text

    with app.state.session_factory() as session:
        researcher = session.scalar(
            select(Membership).where(Membership.role == MembershipRole.RESEARCHER)
        ).user
        assert (
            authorize_participant_data_read(session, researcher, participant_id).study_id
            is not None
        )

    withdrawn = client.post(f"/api/patient/enrollments/{enrollment_id}/withdraw", headers=headers)
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["sharing_enabled"] is False

    with app.state.session_factory() as session:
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
    bootstrap_demo(demo_settings, password="fieldwork-demo-only")
    bootstrap_demo(demo_settings, password="fieldwork-demo-only")

    with app.state.session_factory() as session:
        assert session.scalar(select(Study).where(Study.code == "DEMO")) is not None
        assert len(list(session.scalars(select(User)))) == 3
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
