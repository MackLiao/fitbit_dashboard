from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from app.jobs import claim_next_job
from app.models import (
    IngestionJob,
    JobAttempt,
    JobStatus,
    RawContribution,
    SourceConnection,
    SourceConnectionStatus,
)

from .conftest import create_participant, create_study, create_user, login


def test_runtime_config_exposes_only_safe_demo_and_provider_capabilities(
    client, demo_client
) -> None:
    non_demo = client.get("/api/runtime")
    assert non_demo.status_code == 200
    assert non_demo.json() == {
        "demo_mode": False,
        "mock_provider_available": False,
        "live_google_available": False,
        "synthetic_archive_import_available": False,
    }

    demo = demo_client.get("/api/runtime")
    assert demo.status_code == 200
    assert demo.json() == {
        "demo_mode": True,
        "mock_provider_available": True,
        "live_google_available": False,
        "synthetic_archive_import_available": True,
    }


def test_demo_patient_can_download_and_queue_a_supported_archive_idempotently(
    demo_app, demo_client, tmp_path
) -> None:
    demo_app.state.settings.private_storage_root = tmp_path
    with demo_app.state.session_factory() as session:
        study = create_study(session, "UPLOAD")
        user = create_user(session, "upload@example.test")
        participant, _ = create_participant(session, user, study, code="P-UPLOAD")
        session.commit()

    headers = login(demo_client, "upload@example.test")
    sample = demo_client.get("/api/patient/contributions/sample")
    assert sample.status_code == 200
    assert sample.headers["content-type"].startswith("application/zip")

    first = demo_client.post(
        "/api/patient/contributions/upload",
        headers=headers,
        files={"file": ("fieldwork-sample.zip", sample.content, "application/zip")},
    )
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "queued"

    duplicate = demo_client.post(
        "/api/patient/contributions/upload",
        headers=headers,
        files={"file": ("duplicate.zip", sample.content, "application/zip")},
    )
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["id"] == first.json()["id"]

    listed = demo_client.get("/api/patient/contributions")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [first.json()["id"]]
    assert "relative_path" not in listed.text
    assert "source_key" not in listed.text
    with demo_app.state.session_factory() as session:
        job = session.get(IngestionJob, first.json()["id"])
        assert job is not None and job.raw_contribution_id is not None
        raw = session.get(RawContribution, job.raw_contribution_id)
        assert raw is not None and raw.is_synthetic is True


def test_demo_mock_connection_is_visible_as_mock_and_disconnect_cancels_future_sync(
    demo_app, demo_client, tmp_path
) -> None:
    demo_app.state.settings.private_storage_root = tmp_path
    with demo_app.state.session_factory() as session:
        study = create_study(session, "MOCK")
        user = create_user(session, "mock@example.test")
        participant, _ = create_participant(session, user, study, code="P-MOCK")
        session.commit()

    headers = login(demo_client, "mock@example.test")
    status = demo_client.get("/api/patient/providers/status")
    assert status.status_code == 200
    assert status.json()["mock_available"] is True
    assert status.json()["live_google_available"] is False

    connected = demo_client.post("/api/patient/sources/mock/connect", headers=headers)
    assert connected.status_code == 202, connected.text
    source_id = connected.json()["source"]["id"]
    job_id = connected.json()["job"]["id"]
    assert connected.json()["source"]["is_mock"] is True

    with demo_app.state.session_factory() as session:
        claim = claim_next_job(session, now=datetime.now(UTC))
        assert claim is not None and str(claim.job_id) == job_id
        session.commit()

    disconnected = demo_client.post(f"/api/patient/sources/{source_id}/disconnect", headers=headers)
    assert disconnected.status_code == 200, disconnected.text
    assert disconnected.json()["status"] == "disconnected"
    manual = demo_client.post(f"/api/patient/sources/{source_id}/sync", headers=headers)
    assert manual.status_code == 409

    with demo_app.state.session_factory() as session:
        source = session.get(SourceConnection, source_id)
        job = session.get(IngestionJob, job_id)
        attempt = session.scalar(select(JobAttempt).where(JobAttempt.job_id == job_id))
        assert source is not None and source.status == SourceConnectionStatus.DISCONNECTED
        assert job is not None and job.status == JobStatus.CANCELLED
        assert (
            attempt is not None and attempt.outcome == "cancelled" and attempt.ended_at is not None
        )


def test_manual_mock_sync_rearms_an_active_unscheduled_connection(
    demo_app, demo_client, tmp_path
) -> None:
    demo_app.state.settings.private_storage_root = tmp_path
    with demo_app.state.session_factory() as session:
        study = create_study(session, "MANUAL-REARM")
        user = create_user(session, "manual-rearm@example.test")
        participant, _ = create_participant(session, user, study, code="P-MANUAL-REARM")
        session.commit()

    headers = login(demo_client, "manual-rearm@example.test")
    connected = demo_client.post("/api/patient/sources/mock/connect", headers=headers)
    assert connected.status_code == 202
    source_id = connected.json()["source"]["id"]
    with demo_app.state.session_factory() as session:
        source = session.get(SourceConnection, source_id)
        assert source is not None
        source.next_sync_at = None
        source.last_error_code = "collection_not_authorized"
        session.commit()

    manual = demo_client.post(f"/api/patient/sources/{source_id}/sync", headers=headers)

    assert manual.status_code == 202
    with demo_app.state.session_factory() as session:
        source = session.get(SourceConnection, source_id)
        assert source is not None
        assert source.status == SourceConnectionStatus.ACTIVE
        assert source.next_sync_at is not None
        assert source.last_error_code is None


def test_upload_limit_is_rejected_before_an_oversized_multipart_request_is_accepted(
    demo_app, demo_client, tmp_path
) -> None:
    demo_app.state.settings.private_storage_root = tmp_path
    demo_app.state.settings.upload_max_bytes = 1_024
    with demo_app.state.session_factory() as session:
        study = create_study(session, "LIMIT")
        user = create_user(session, "limit@example.test")
        create_participant(session, user, study, code="P-LIMIT")
        session.commit()

    headers = login(demo_client, "limit@example.test")
    response = demo_client.post(
        "/api/patient/contributions/upload",
        headers=headers,
        files={"file": ("oversized.zip", b"x" * 4_096, "application/zip")},
    )
    assert response.status_code == 413


def test_streamed_oversized_upload_without_content_length_has_a_413_receipt(
    demo_app, demo_client, tmp_path
) -> None:
    """The stream counter must convert a parser-aborted multipart body into 413."""

    demo_app.state.settings.private_storage_root = tmp_path
    demo_app.state.settings.upload_max_bytes = 1_024
    with demo_app.state.session_factory() as session:
        study = create_study(session, "STREAM-LIMIT")
        user = create_user(session, "stream-limit@example.test")
        create_participant(session, user, study, code="P-STREAM-LIMIT")
        session.commit()

    headers = login(demo_client, "stream-limit@example.test")
    headers["content-type"] = "multipart/form-data; boundary=review"
    body = (
        b"--review\r\n"
        b'Content-Disposition: form-data; name="file"; filename="big.zip"\r\n'
        b"Content-Type: application/zip\r\n\r\n" + b"x" * 4_096 + b"\r\n--review--\r\n"
    )
    response = demo_client.post(
        "/api/patient/contributions/upload",
        headers=headers,
        content=iter((body[:512], body[512:])),
    )
    assert response.status_code == 413, response.text
    assert response.json()["detail"] == "Upload exceeds the configured size limit."
