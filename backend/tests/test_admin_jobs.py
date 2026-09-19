from __future__ import annotations

from datetime import UTC, datetime

from app.jobs import create_import_job
from app.models import ContributionKind, IngestionJob, JobStatus, RawContribution

from .conftest import create_participant, create_study, create_user, grant_admin, login


def _failed_import_job(session, participant_id, *, seed: str) -> IngestionJob:
    raw = RawContribution(
        participant_id=participant_id,
        kind=ContributionKind.UPLOAD,
        content_digest=seed * 64,
        relative_path=f"raw/{seed * 64}.zip",
        source_label="fixture",
        parser_version="fitbit-research-export/v1",
        is_synthetic=True,
    )
    session.add(raw)
    session.flush()
    job = create_import_job(session, participant_id, raw, requested_by_user_id=None)
    job.status = JobStatus.FAILED
    job.completed_at = datetime.now(UTC)
    job.failure_code = "archive_invalid"
    job.failure_detail = "The archive is not a ZIP file."
    session.flush()
    return job


def test_admin_job_receipts_are_safe_and_retry_rechecks_collection_authorization(
    app, client
) -> None:
    with app.state.session_factory() as session:
        study = create_study(session, "ADMIN-JOBS")
        patient = create_user(session, "admin-jobs-patient@example.test")
        participant, _ = create_participant(session, patient, study, code="P-ADMIN-JOBS")
        admin = create_user(session, "admin-jobs-admin@example.test")
        grant_admin(session, admin)
        retryable = _failed_import_job(session, participant.id, seed="a")
        revoked = _failed_import_job(session, participant.id, seed="b")
        retryable_id = retryable.id
        revoked_id = revoked.id
        session.commit()

    headers = login(client, "admin-jobs-admin@example.test")
    listed = client.get("/api/admin/jobs")
    assert listed.status_code == 200, listed.text
    receipt = next(item for item in listed.json() if item["id"] == str(retryable_id))
    assert receipt["status"] == "failed"
    for private_field in (
        "participant_id",
        "participant_code",
        "raw_contribution_id",
        "source_connection_id",
        "relative_path",
        "claim_token",
    ):
        assert private_field not in receipt

    retried = client.post(f"/api/admin/jobs/{retryable_id}/retry", headers=headers)
    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "queued"

    with app.state.session_factory() as session:
        patient = session.get(type(patient), patient.id)
        assert patient is not None
        patient.is_active = False
        session.commit()

    denied = client.post(f"/api/admin/jobs/{revoked_id}/retry", headers=headers)
    assert denied.status_code == 409
    assert "active" in denied.json()["detail"]
