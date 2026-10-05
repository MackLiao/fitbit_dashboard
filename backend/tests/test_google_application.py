from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.config import Settings

from .conftest import create_participant, create_study, create_user, grant_admin, login


@pytest.fixture
def google_setup(app, client, tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    from pydantic import SecretStr

    from app.api import google
    from app.google_connection import SCOPE_BY_METRIC, VerifiedGrant
    from app.models import ConsentRecord

    settings = app.state.settings
    settings.google_health_enabled = True
    settings.google_oauth_client_id = "test-client.apps.googleusercontent.com"
    settings.google_oauth_client_secret = SecretStr("fake-client-secret")
    settings.google_oauth_redirect_uri = "http://127.0.0.1:8000/api/patient/sources/google/callback"
    settings.google_token_encryption_key = SecretStr(Fernet.generate_key().decode())
    settings.private_storage_root = tmp_path
    with app.state.session_factory.begin() as db:
        study = create_study(db, "LIVE")
        study.consent_version = "lab-v1"
        study.consent_text = "Test study document supplied by a lab. This is test evidence only."
        user = create_user(db, "patient@example.test")
        participant, enrollment = create_participant(db, user, study, code="P-LIVE")
        consent = db.query(ConsentRecord).filter_by(enrollment_id=enrollment.id).one()
        consent.document_version = study.consent_version
        consent.document_text = study.consent_text
        admin = create_user(db, "admin@example.test")
        grant_admin(db, admin)
        ids = (participant.id, enrollment.id, study.id)
    monkeypatch.setattr(
        google,
        "exchange_and_identify",
        lambda *args, **kwargs: VerifiedGrant(
            "fake-refresh-token", frozenset(SCOPE_BY_METRIC.values()), "a" * 64
        ),
    )
    return ids, login(client, "patient@example.test")


def connect(client, headers):
    from urllib.parse import parse_qs, urlsplit

    response = client.post("/api/patient/sources/google/authorize", headers=headers)
    assert response.status_code == 200, response.text
    url = response.json()["authorization_url"]
    query = parse_qs(urlsplit(url).query)
    assert query["access_type"] == ["offline"]
    assert query["code_challenge_method"] == ["S256"]
    state = query["state"][0]
    response = client.get(
        "/api/patient/sources/google/callback",
        params={"state": state, "code": "fake-code"},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"].endswith("google=connected"), response.headers
    return state


def test_live_google_requires_complete_secure_configuration():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, google_health_enabled=True)


def test_google_grant_cipher_binds_ciphertext_to_connection():
    from cryptography.fernet import Fernet

    from app.google_connection import decrypt_secret, encrypt_secret

    settings = Settings(_env_file=None, google_token_encryption_key=Fernet.generate_key().decode())
    encrypted = encrypt_secret(settings, "connection-a", "private-refresh-token")
    assert "private-refresh-token" not in encrypted
    assert decrypt_secret(settings, "connection-a", encrypted) == "private-refresh-token"
    with pytest.raises(ValueError):
        decrypt_secret(settings, "connection-b", encrypted)


def test_window_selection_keeps_today_and_backfills_one_day():
    from app.google_sync import sync_windows

    now = datetime(2026, 10, 5, 12, tzinfo=UTC)
    windows = sync_windows(now.date() - timedelta(days=30), now=now)
    assert len(windows) == 2
    assert windows[0][0].date() == now.date()
    assert windows[1][0].date() == now.date() - timedelta(days=30)
    assert all(end - start == timedelta(days=1) for start, end in windows)


def test_overlapping_transport_logging_scopes_do_not_restore_early():
    import logging
    import threading

    from app.google_probe import _suppress_sensitive_transport_logging

    logger = logging.getLogger("httpx")
    original = logger.level
    entered, release = threading.Event(), threading.Event()
    logger.setLevel(logging.DEBUG)

    def overlap():
        with _suppress_sensitive_transport_logging():
            entered.set()
            assert release.wait(5)

    try:
        with _suppress_sensitive_transport_logging():
            thread = threading.Thread(target=overlap)
            thread.start()
            assert entered.wait(5)
        assert logger.level >= logging.WARNING
        release.set()
        thread.join(5)
        assert not thread.is_alive()
        assert logger.level == logging.DEBUG
    finally:
        release.set()
        logger.setLevel(original)


def test_oauth_is_session_bound_and_denial_consumes_attempt(app, client, google_setup):
    from urllib.parse import parse_qs, urlsplit

    from fastapi.testclient import TestClient

    _, headers = google_setup
    assert (
        client.post(
            "/api/patient/sources/google/authorize", headers={"Origin": "http://testserver"}
        ).status_code
        == 403
    )
    result = client.post("/api/patient/sources/google/authorize", headers=headers)
    state = parse_qs(urlsplit(result.json()["authorization_url"]).query)["state"][0]
    with TestClient(app) as other:
        login(other, "admin@example.test")
        response = other.get(
            "/api/patient/sources/google/callback",
            params={"state": state, "code": "fake"},
            follow_redirects=False,
        )
        assert response.headers["location"].endswith("google=expired")
    response = client.get(
        "/api/patient/sources/google/callback",
        params={"state": state, "error": "access_denied"},
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("google=denied")
    assert response.headers["cache-control"] == "no-store"
    response = client.get(
        "/api/patient/sources/google/callback",
        params={"state": state, "code": "fake"},
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("google=expired")


def test_disconnect_removes_grant_cancels_jobs_and_requests_remote_revocation(
    app, client, google_setup, monkeypatch
):
    from sqlalchemy import select

    from app import google_connection
    from app.models import GoogleGrant, IngestionJob, JobStatus, SourceConnection

    _, headers = google_setup
    connect(client, headers)
    calls = []
    monkeypatch.setattr(google_connection, "revoke_refresh_token", calls.append)
    source_id = client.get("/api/patient/sources").json()[0]["id"]
    response = client.post(f"/api/patient/sources/{source_id}/disconnect", headers=headers)
    assert response.status_code == 200
    assert response.json()["granted_metrics"] == []
    assert calls == ["fake-refresh-token"]
    with app.state.session_factory() as db:
        assert db.scalar(select(GoogleGrant)) is None
        assert db.scalar(select(IngestionJob)).status == JobStatus.CANCELLED
        assert db.scalar(select(SourceConnection)).google_identity_hash is not None


@pytest.mark.parametrize("failure", ["transient", "consent", "permissions"])
def test_failed_collection_never_advances_cursor_or_publishes(
    app, client, google_setup, monkeypatch, failure
):
    from sqlalchemy import select

    from app import google_sync
    from app.google_connection import GoogleConnectionError
    from app.jobs import claim_next_job
    from app.models import Enrollment, GoogleGrant, JobStatus, RawContribution
    from app.providers import GoogleHealthV4Adapter, ProviderTransientError
    from app.storage import PrivateStorage
    from app.worker import process_claimed_job

    (_, enrollment_id, _), headers = google_setup
    connect(client, headers)
    monkeypatch.setattr(
        google_sync, "refresh_access", lambda *args: ("fake-access", "fake-refresh")
    )

    def fail(self, client, data_type, **kwargs):
        self.before_page()
        if failure == "transient":
            raise ProviderTransientError("Temporary provider failure")
        if failure == "permissions":
            raise GoogleConnectionError("Google permission changed")
        with app.state.session_factory.begin() as db:
            db.get(Enrollment, enrollment_id).sharing_enabled = False
        return []

    monkeypatch.setattr(GoogleHealthV4Adapter, "reconcile_data_points", fail)
    with app.state.session_factory.begin() as db:
        original_cursor = db.scalar(select(GoogleGrant)).history_next
        claim = claim_next_job(db)
    result = process_claimed_job(
        app.state.session_factory,
        PrivateStorage(app.state.settings.private_storage_root),
        claim,
        settings=app.state.settings,
    )
    assert (
        result.status
        == {
            "transient": JobStatus.QUEUED,
            "consent": JobStatus.CANCELLED,
            "permissions": JobStatus.FAILED,
        }[failure]
    )
    with app.state.session_factory() as db:
        assert db.scalar(select(GoogleGrant)).history_next == original_cursor
        assert db.scalar(select(RawContribution)) is None


def test_oauth_saves_only_encrypted_grant_and_consumes_state(app, client, google_setup):
    from sqlalchemy import select

    from app.google_connection import decrypt_secret
    from app.models import GoogleGrant, GoogleOAuthAttempt

    _, headers = google_setup
    state = connect(client, headers)
    with app.state.session_factory() as db:
        grant = db.scalar(select(GoogleGrant))
        assert "fake-refresh-token" not in grant.encrypted_refresh_token
        assert (
            decrypt_secret(app.state.settings, str(grant.source_id), grant.encrypted_refresh_token)
            == "fake-refresh-token"
        )
        assert db.scalar(select(GoogleOAuthAttempt)) is None
    replay = client.get(
        "/api/patient/sources/google/callback",
        params={"state": state, "code": "fake-code"},
        follow_redirects=False,
    )
    assert replay.headers["location"].endswith("google=expired")
    sources = client.get("/api/patient/sources")
    assert sources.json()[0]["granted_metrics"] == ["steps", "heart_rate", "sleep"]
    assert "fake-refresh-token" not in sources.text
    assert "identity" not in sources.text


def test_new_consent_version_stops_collection_until_reviewed(app, client, google_setup):
    from sqlalchemy import select

    from app.models import ConsentRecord
    from app.publication import PublicationAuthorizationError, assert_collection_authorized

    (participant_id, enrollment_id, study_id), _ = google_setup
    headers = login(client, "admin@example.test")
    new_text = "Revised study document from the lab requiring renewed agreement."
    response = client.patch(
        f"/api/admin/studies/{study_id}",
        headers=headers,
        json={"consent_version": "lab-v2", "consent_text": new_text},
    )
    assert response.status_code == 200, response.text
    with app.state.session_factory() as db:
        with pytest.raises(PublicationAuthorizationError):
            assert_collection_authorized(db, participant_id, real=True)
    headers = login(client, "patient@example.test")
    assert client.post("/api/patient/sources/google/authorize", headers=headers).status_code == 409
    assert (
        client.post(
            f"/api/patient/enrollments/{enrollment_id}/consent",
            headers=headers,
            json={"document_version": "lab-v1"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/patient/enrollments/{enrollment_id}/consent",
            headers=headers,
            json={"document_version": "lab-v2"},
        ).status_code
        == 200
    )
    with app.state.session_factory() as db:
        assert_collection_authorized(db, participant_id, real=True)
        records = list(db.scalars(select(ConsentRecord).order_by(ConsentRecord.revision)))
        assert len(records) == 2
        assert records[1].document_text == new_text
        assert records[0].document_text != new_text


def test_demo_consent_cannot_enable_google(app, client, google_setup):
    from app.models import Study

    (_, _, study_id), headers = google_setup
    with app.state.session_factory.begin() as db:
        study = db.get(Study, study_id)
        study.consent_version = None
        study.consent_text = None
    assert client.post("/api/patient/sources/google/authorize", headers=headers).status_code == 409


def test_disconnect_during_oauth_exchange_fences_callback(app, client, google_setup, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from app.api import google
    from app.google_connection import SCOPE_BY_METRIC, VerifiedGrant

    _, headers = google_setup
    result = client.post("/api/patient/sources/google/authorize", headers=headers)
    state = parse_qs(urlsplit(result.json()["authorization_url"]).query)["state"][0]
    source_id = client.get("/api/patient/sources").json()[0]["id"]

    def exchange(*args, **kwargs):
        assert (
            client.post(f"/api/patient/sources/{source_id}/disconnect", headers=headers).status_code
            == 200
        )
        return VerifiedGrant("fake-refresh-token", frozenset(SCOPE_BY_METRIC.values()), "a" * 64)

    monkeypatch.setattr(google, "exchange_and_identify", exchange)
    response = client.get(
        "/api/patient/sources/google/callback",
        params={"state": state, "code": "fake"},
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("google=expired")
    assert client.get("/api/patient/sources").json()[0]["status"] == "disconnected"


def test_sync_replaces_empty_windows_without_erasing_other_sources(
    app, client, google_setup, monkeypatch
):
    from sqlalchemy import func, select

    from app import google_sync
    from app.jobs import claim_next_job, create_source_sync_job
    from app.models import (
        CurrentObservationIdentity,
        GoogleGrant,
        JobStatus,
        RawContribution,
        SourceConnection,
    )
    from app.providers import GoogleHealthV4Adapter
    from app.storage import PrivateStorage
    from app.worker import process_claimed_job

    (participant_id, _, _), headers = google_setup
    connect(client, headers)
    monkeypatch.setattr(
        google_sync, "refresh_access", lambda *args: ("fake-access", "fake-refresh-rotated")
    )
    populated = True

    def reconcile(self, client, data_type, *, filter_expression):
        self.before_page()
        if not populated or data_type != "steps":
            return []
        start = filter_expression.split('"')[1]
        end = (
            datetime.fromisoformat(start.replace("Z", "+00:00")) + timedelta(minutes=1)
        ).isoformat()
        return [
            {
                "steps": {
                    "interval": {
                        "startTime": start,
                        "endTime": end,
                        "startUtcOffset": "0s",
                        "endUtcOffset": "0s",
                    },
                    "count": "42",
                }
            }
        ]

    monkeypatch.setattr(GoogleHealthV4Adapter, "reconcile_data_points", reconcile)
    storage = PrivateStorage(app.state.settings.private_storage_root)

    def run():
        with app.state.session_factory.begin() as db:
            claim = claim_next_job(db)
        return process_claimed_job(
            app.state.session_factory, storage, claim, settings=app.state.settings
        )

    assert run().status == JobStatus.SUCCEEDED
    with app.state.session_factory.begin() as db:
        source = db.scalar(select(SourceConnection))
        grant = db.get(GoogleGrant, source.id)
        assert grant.history_next == datetime.now(UTC).date() - timedelta(days=2)
        observations = list(db.scalars(select(CurrentObservationIdentity)))
        assert len(observations) == 2
        # Repeat the same historical day so empty successful snapshots clear it.
        grant.history_next += timedelta(days=1)
        source_id = source.id
    # Publish a valid independent source candidate through the normal writer.
    from app.jobs import claim_job_by_id
    from app.models import ProvenanceKind, SourceProvider
    from app.normalization import NormalizedContribution, StepInterval
    from app.publication import publish_contribution

    peer = observations[0]
    with app.state.session_factory.begin() as db:
        other = SourceConnection(participant_id=participant_id, provider=SourceProvider.MOCK)
        db.add(other)
        db.flush()
        other_job = create_source_sync_job(db, participant_id, other.id)
        other_claim = claim_job_by_id(db, other_job.id)
        publish_contribution(
            db,
            storage,
            other_claim,
            NormalizedContribution(
                source_label="Other source",
                steps=(
                    StepInterval(
                        start_time_utc=peer.start_time_utc,
                        end_time_utc=peer.end_time_utc,
                        start_offset_seconds=0,
                        end_offset_seconds=0,
                        local_date=peer.local_date,
                        count=42,
                        source_key="other-key",
                        source_revision=0,
                        source_origin="other",
                    ),
                ),
            ),
            provenance=ProvenanceKind.MOCK,
        )
        create_source_sync_job(db, participant_id, source_id)
    populated = False
    assert run().status == JobStatus.SUCCEEDED
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(RawContribution)) == 2
        observations = list(db.scalars(select(CurrentObservationIdentity)))
        assert len(observations) == 1
        assert observations[0].source_origin.startswith("sync:mock:")


def test_actual_google_libraries_exchange_partial_scope_and_rotate_refresh(app, google_setup):
    import httpx

    from app.google_connection import SCOPE_BY_METRIC, exchange_and_identify, refresh_access

    scope = SCOPE_BY_METRIC["steps"]
    requests = []

    def token_response(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "access_token": "fake-access",
                "refresh_token": "fake-rotated",
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": scope,
            },
        )

    transport = httpx.MockTransport(token_response)
    grant = exchange_and_identify(
        app.state.settings,
        state="test-state",
        verifier="v" * 64,
        code="fake-code",
        token_transport=transport,
        api_transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"healthUserId": "private-health-id"})
        ),
    )
    assert grant.scopes == frozenset({scope})
    assert grant.refresh_token == "fake-rotated"
    assert "private-health-id" not in grant.identity_hash
    assert refresh_access(app.state.settings, grant.refresh_token, token_transport=transport) == (
        "fake-access",
        "fake-rotated",
    )
    assert b"grant_type=authorization_code" in requests[0].content
    assert b"code_verifier=" in requests[0].content
    assert b"grant_type=refresh_token" in requests[1].content


@pytest.mark.parametrize("status", [400, 401, 429, 503])
def test_refresh_errors_are_safe_and_transient_failures_remain_retryable(app, google_setup, status):
    import httpx

    from app.google_connection import GoogleConnectionError, refresh_access
    from app.providers import ProviderTransientError

    exception = GoogleConnectionError if status in {400, 401} else ProviderTransientError
    with pytest.raises(exception) as error:
        refresh_access(
            app.state.settings,
            "fake-sensitive-refresh",
            token_transport=httpx.MockTransport(
                lambda request: httpx.Response(status, text="fake-sensitive-provider-body")
            ),
        )
    assert "fake-sensitive" not in str(error.value)


def test_snapshot_deletes_sleep_but_does_not_delete_ungranted_metrics(
    app, client, google_setup, monkeypatch
):
    from sqlalchemy import func, select

    from app import google_sync
    from app.google_connection import SCOPE_BY_METRIC
    from app.jobs import claim_next_job, create_source_sync_job
    from app.models import (
        CurrentObservationIdentity,
        CurrentSleepSession,
        GoogleGrant,
        JobStatus,
        PartitionMetric,
        SleepSessionRevision,
        SourceConnection,
    )
    from app.providers import GoogleHealthV4Adapter
    from app.storage import PrivateStorage
    from app.worker import process_claimed_job

    (participant_id, _, _), headers = google_setup
    connect(client, headers)
    monkeypatch.setattr(
        google_sync, "refresh_access", lambda *args: ("fake-access", "fake-refresh")
    )
    populated = True
    calls = []

    def reconcile(self, client, data_type, *, filter_expression):
        self.before_page()
        calls.append(data_type)
        if not populated:
            return []
        start = datetime.fromisoformat(filter_expression.split('"')[1].replace("Z", "+00:00"))
        at = start + timedelta(hours=8)
        interval = {
            "startTime": (at - timedelta(hours=1)).isoformat(),
            "endTime": at.isoformat(),
            "startUtcOffset": "0s",
            "endUtcOffset": "0s",
        }
        if data_type == "steps":
            return [{"steps": {"interval": interval, "count": 100}}]
        if data_type == "heart-rate":
            return [
                {
                    "heartRate": {
                        "sampleTime": {"physicalTime": at.isoformat(), "utcOffset": "0s"},
                        "beatsPerMinute": 65,
                    }
                }
            ]
        return [
            {
                "sleep": {
                    "interval": interval,
                    "type": "STAGES",
                    "metadata": {"processed": True, "stagesStatus": "SUCCEEDED"},
                    "stages": [{**interval, "type": "DEEP"}],
                }
            }
        ]

    monkeypatch.setattr(GoogleHealthV4Adapter, "reconcile_data_points", reconcile)
    storage = PrivateStorage(app.state.settings.private_storage_root)

    def run():
        with app.state.session_factory.begin() as db:
            claim = claim_next_job(db)
        result = process_claimed_job(
            app.state.session_factory, storage, claim, settings=app.state.settings
        )
        assert result.status == JobStatus.SUCCEEDED, result

    def again(scopes):
        with app.state.session_factory.begin() as db:
            source = db.scalar(select(SourceConnection))
            grant = db.get(GoogleGrant, source.id)
            grant.history_next = datetime.now(UTC).date() - timedelta(days=1)
            grant.scopes = scopes
            create_source_sync_job(db, participant_id, source.id)

    run()
    populated = False
    calls.clear()
    again([SCOPE_BY_METRIC["steps"]])
    run()
    assert set(calls) == {"steps"}
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(CurrentSleepSession)) == 2
        assert (
            db.scalar(
                select(func.count())
                .select_from(CurrentObservationIdentity)
                .where(CurrentObservationIdentity.metric == PartitionMetric.HEART_RATE)
            )
            == 2
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(CurrentObservationIdentity)
                .where(CurrentObservationIdentity.metric == PartitionMetric.STEPS)
            )
            == 0
        )
    again(list(SCOPE_BY_METRIC.values()))
    run()
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(CurrentSleepSession)) == 0
        assert db.scalar(select(func.count()).select_from(CurrentObservationIdentity)) == 0
        assert db.scalar(select(func.count()).select_from(SleepSessionRevision)) == 2


def test_heart_rate_reconciliation_is_bounded_per_day_as_history_grows(
    app, client, google_setup, monkeypatch
):
    from sqlalchemy import func, select

    from app import google_sync, source_index
    from app.google_connection import SCOPE_BY_METRIC
    from app.jobs import claim_next_job, create_source_sync_job
    from app.models import CurrentObservationIdentity, GoogleGrant, JobStatus, SourceConnection
    from app.providers import GoogleHealthV4Adapter
    from app.storage import PrivateStorage
    from app.worker import process_claimed_job

    (participant_id, _, _), headers = google_setup
    connect(client, headers)
    monkeypatch.setattr(
        google_sync, "refresh_access", lambda *args: ("fake-access", "fake-refresh")
    )
    # Scaled-down limit models dense intraday data: each day fits comfortably,
    # but loading every neighboring day at once would exceed the memory guard.
    monkeypatch.setattr(source_index, "MAX_RECONCILIATION_SOURCE_ROWS", 100)
    with app.state.session_factory.begin() as db:
        db.scalar(select(GoogleGrant)).scopes = [SCOPE_BY_METRIC["heart_rate"]]

    def reconcile(self, client, data_type, *, filter_expression):
        self.before_page()
        start = datetime.fromisoformat(filter_expression.split('"')[1].replace("Z", "+00:00"))
        return [
            {
                "heartRate": {
                    "sampleTime": {
                        "physicalTime": (start + timedelta(seconds=index)).isoformat(),
                        "utcOffset": "0s",
                    },
                    "beatsPerMinute": 65,
                }
            }
            for index in range(50)
        ]

    monkeypatch.setattr(GoogleHealthV4Adapter, "reconcile_data_points", reconcile)
    for iteration in range(2):
        with app.state.session_factory.begin() as db:
            if iteration:
                create_source_sync_job(db, participant_id, db.scalar(select(SourceConnection.id)))
            claim = claim_next_job(db)
        result = process_claimed_job(
            app.state.session_factory,
            PrivateStorage(app.state.settings.private_storage_root),
            claim,
            settings=app.state.settings,
        )
        assert result.status == JobStatus.SUCCEEDED, result
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(CurrentObservationIdentity)) == 150


def test_withdrawal_before_callback_prevents_token_exchange(app, client, google_setup, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from app.api import google
    from app.models import Enrollment

    (_, enrollment_id, _), headers = google_setup
    response = client.post("/api/patient/sources/google/authorize", headers=headers)
    state = parse_qs(urlsplit(response.json()["authorization_url"]).query)["state"][0]
    with app.state.session_factory.begin() as db:
        db.get(Enrollment, enrollment_id).sharing_enabled = False
    called = []
    monkeypatch.setattr(
        google, "exchange_and_identify", lambda *args, **kwargs: called.append(True)
    )
    response = client.get(
        "/api/patient/sources/google/callback",
        params={"state": state, "code": "fake-code"},
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("google=failed")
    assert called == []


def test_application_environment_is_private_and_never_regenerates_its_key(tmp_path):
    import shutil
    import stat
    import subprocess
    import sys
    from pathlib import Path

    from dotenv import dotenv_values

    from .test_google_health_credentials import _credential_document, _write_json

    root = Path(__file__).resolve().parents[2]
    sandbox = tmp_path / "checkout"
    scripts = sandbox / "scripts"
    scripts.mkdir(parents=True)
    for name in ("google-health-app-env.py", "google-health-credentials.py"):
        shutil.copy(root / "scripts" / name, scripts / name)
    source = _write_json(tmp_path / "client.json", _credential_document())
    command = [sys.executable, str(scripts / "google-health-app-env.py"), str(source)]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    destination = sandbox / ".local/google-health/application.env"
    original = destination.read_bytes()
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    assert stat.S_IMODE(destination.parent.stat().st_mode) == 0o700
    parsed = dotenv_values(destination)
    assert parsed["GOOGLE_OAUTH_CLIENT_SECRET"] == _credential_document()["web"]["client_secret"]
    assert parsed["GOOGLE_TOKEN_ENCRYPTION_KEY"] not in result.stdout + result.stderr
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 2
    assert destination.read_bytes() == original


def test_one_health_identity_cannot_be_linked_to_two_participants(app, client, google_setup):
    from urllib.parse import parse_qs, urlsplit

    from fastapi.testclient import TestClient
    from sqlalchemy import func, select

    from app.models import (
        ConsentRecord,
        GoogleGrant,
        SourceConnection,
        SourceConnectionStatus,
        Study,
    )

    (_, _, study_id), headers = google_setup
    connect(client, headers)
    with app.state.session_factory.begin() as db:
        study = db.get(Study, study_id)
        user = create_user(db, "other@example.test")
        _, enrollment = create_participant(db, user, study, code="P-OTHER")
        consent = db.scalar(
            select(ConsentRecord).where(ConsentRecord.enrollment_id == enrollment.id)
        )
        consent.document_version = study.consent_version
        consent.document_text = study.consent_text
    with TestClient(app) as other:
        headers = login(other, "other@example.test")
        response = other.post("/api/patient/sources/google/authorize", headers=headers)
        state = parse_qs(urlsplit(response.json()["authorization_url"]).query)["state"][0]
        response = other.get(
            "/api/patient/sources/google/callback",
            params={"state": state, "code": "fake-code"},
            follow_redirects=False,
        )
        assert response.headers["location"].endswith("google=account_unavailable")
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(GoogleGrant)) == 1
        assert (
            db.scalar(
                select(func.count())
                .select_from(SourceConnection)
                .where(SourceConnection.status == SourceConnectionStatus.ACTIVE)
            )
            == 1
        )


def test_google_scheduler_resumes_only_with_current_consent(app, client, google_setup):
    from sqlalchemy import select

    from app.google_sync import schedule_due_google_sources
    from app.jobs import cancel_source_jobs
    from app.models import Enrollment, SourceConnection

    (_, enrollment_id, _), headers = google_setup
    connect(client, headers)
    now = datetime.now(UTC)
    with app.state.session_factory.begin() as db:
        source = db.scalar(select(SourceConnection))
        cancel_source_jobs(db, source.id)
        source.next_sync_at = now
        db.get(Enrollment, enrollment_id).sharing_enabled = False
    assert schedule_due_google_sources(app.state.session_factory, app.state.settings, now=now) == 0
    with app.state.session_factory.begin() as db:
        source = db.scalar(select(SourceConnection))
        assert source.last_error_code == "collection_not_authorized"
        source.next_sync_at = now
        db.get(Enrollment, enrollment_id).sharing_enabled = True
    assert schedule_due_google_sources(app.state.session_factory, app.state.settings, now=now) == 1
    assert schedule_due_google_sources(app.state.session_factory, app.state.settings, now=now) == 0
