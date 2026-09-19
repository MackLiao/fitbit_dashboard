from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from alembic import command
from app.config import Settings
from app.db import assert_safe_test_database_url
from app.main import create_app
from app.models import (
    ConsentRecord,
    ConsentStatus,
    Enrollment,
    EnrollmentStatus,
    Invitation,
    Membership,
    MembershipRole,
    Participant,
    Study,
    User,
)
from app.security import hash_password, hash_token

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://testserver"
PASSWORD = "correct-horse-battery-staple"


def _schema_url(base_url: str, schema: str) -> str:
    url = make_url(base_url)
    options = url.query.get("options", "")
    return url.update_query_dict(
        {"options": f"{options} -csearch_path={schema}".strip()}
    ).render_as_string(hide_password=False)


@pytest.fixture()
def migrated_database_url() -> Iterator[str]:
    base_url = os.environ.get("TEST_DATABASE_URL")
    if not base_url:
        pytest.exit("TEST_DATABASE_URL must point to an isolated PostgreSQL test database.")
    assert_safe_test_database_url(base_url)

    schema = f"pytest_{uuid.uuid4().hex}"
    admin_engine = create_engine(base_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))

    schema_url = _schema_url(base_url, schema)
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    previous_database_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = schema_url
    try:
        command.upgrade(alembic_config, "head")
    finally:
        if previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_database_url

    try:
        yield schema_url
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin_engine.dispose()


@pytest.fixture()
def app(migrated_database_url: str):
    return create_app(
        Settings(
            database_url=migrated_database_url,
            app_env="test",
            allowed_origins=[ORIGIN],
            public_web_origin=ORIGIN,
            cookie_secure=False,
            demo_mode=False,
        )
    )


@pytest.fixture()
def demo_app(migrated_database_url: str):
    return create_app(
        Settings(
            database_url=migrated_database_url,
            app_env="test",
            allowed_origins=[ORIGIN],
            public_web_origin=ORIGIN,
            cookie_secure=False,
            demo_mode=True,
        )
    )


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def demo_client(demo_app) -> Iterator[TestClient]:
    with TestClient(demo_app) as test_client:
        yield test_client


def create_user(session, email: str, *, active: bool = True, password: str = PASSWORD) -> User:
    user = User(email=email, password_hash=hash_password(password), is_active=active)
    session.add(user)
    session.flush()
    return user


def create_study(session, code: str, *, active: bool = True) -> Study:
    study = Study(code=code, name=f"Study {code}", is_active=active)
    session.add(study)
    session.flush()
    return study


def grant_admin(session, user: User) -> Membership:
    membership = Membership(
        user_id=user.id, role=MembershipRole.ADMIN, study_id=None, is_active=True
    )
    session.add(membership)
    session.flush()
    return membership


def grant_researcher(session, user: User, study: Study, *, active: bool = True) -> Membership:
    membership = Membership(
        user_id=user.id,
        role=MembershipRole.RESEARCHER,
        study_id=study.id,
        is_active=active,
    )
    session.add(membership)
    session.flush()
    return membership


def create_participant(
    session,
    user: User,
    study: Study,
    *,
    code: str,
    status: EnrollmentStatus = EnrollmentStatus.ACTIVE,
    eligible: bool = True,
    sharing: bool = True,
    consented: bool = True,
) -> tuple[Participant, Enrollment]:
    participant = Participant(user_id=user.id, participant_code=code)
    session.add(participant)
    session.flush()
    enrollment = Enrollment(
        participant_id=participant.id,
        study_id=study.id,
        status=status,
        is_eligible=eligible,
        sharing_enabled=sharing,
    )
    session.add(enrollment)
    session.flush()
    if consented:
        session.add(
            ConsentRecord(
                enrollment_id=enrollment.id,
                revision=1,
                document_version="demo-nonproduction-v1",
                status=ConsentStatus.GRANTED,
            )
        )
    session.flush()
    return participant, enrollment


def create_invitation(
    session,
    *,
    email: str,
    role: MembershipRole,
    study: Study | None,
    token: str,
    expires_at: datetime | None = None,
) -> Invitation:
    invitation = Invitation(
        email=email,
        role=role,
        study_id=study.id if study else None,
        token_hash=hash_token(token),
        expires_at=expires_at or datetime.now(UTC) + timedelta(hours=1),
    )
    session.add(invitation)
    session.flush()
    return invitation


def login(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": email, "password": password},
    )
    assert response.status_code == 200, response.text
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}
