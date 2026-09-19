from __future__ import annotations

import io
import json
import struct
import zipfile
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select

import app.worker as worker_module
from app.ingestion import build_sample_archive, sample_archive_date
from app.jobs import claim_next_job, create_import_job, create_source_sync_job
from app.models import (
    ConsentRecord,
    ConsentStatus,
    ContributionKind,
    Enrollment,
    IngestionJob,
    JobStatus,
    PartitionMetric,
    RawContribution,
    SourceConnection,
    SourceConnectionStatus,
    SourceProvider,
    Study,
    User,
)
from app.publication import select_current_dataset
from app.storage import PrivateStorage
from app.worker import process_claimed_job, schedule_due_mock_sources

from .conftest import create_participant, create_study, create_user


def _queue_archive(session, participant_id, storage: PrivateStorage, payload: bytes):
    stored = storage.write_raw(payload, suffix=".zip")
    raw = RawContribution(
        participant_id=participant_id,
        kind=ContributionKind.UPLOAD,
        content_digest=stored.content_digest,
        relative_path=stored.relative_path,
        source_label="uploaded-fixture",
        parser_version="fitbit-research-export/v1",
        is_synthetic=True,
    )
    session.add(raw)
    session.flush()
    job = create_import_job(session, participant_id, raw, requested_by_user_id=None)
    session.flush()
    claim = claim_next_job(session, now=datetime.now(UTC))
    assert claim is not None and claim.job_id == job.id
    return job.id, claim


def test_worker_imports_supported_archive_and_leaves_prior_current_data_after_invalid_job(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as session:
        study = create_study(session, "WORK")
        user = create_user(session, "worker@example.test")
        participant, _ = create_participant(session, user, study, code="P-WORK")
        first_job_id, first_claim = _queue_archive(
            session, participant.id, storage, build_sample_archive(seed="worker-first")
        )
        session.commit()

    first_result = process_claimed_job(
        app.state.session_factory, storage, first_claim, allow_mock=True
    )
    assert first_result.status == JobStatus.SUCCEEDED
    with app.state.session_factory() as session:
        current = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, sample_archive_date()
        )
        first_job = session.get(type(first_claim.job), first_job_id)
        assert current is not None
        assert first_job is not None and first_job.status == JobStatus.SUCCEEDED

    with app.state.session_factory() as session:
        invalid_job_id, invalid_claim = _queue_archive(
            session, participant.id, storage, b"not a ZIP"
        )
        session.commit()

    invalid_result = process_claimed_job(
        app.state.session_factory, storage, invalid_claim, allow_mock=True
    )
    assert invalid_result.status == JobStatus.FAILED
    with app.state.session_factory() as session:
        current = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, sample_archive_date()
        )
        invalid_job = session.get(type(invalid_claim.job), invalid_job_id)
        assert current is not None
        assert invalid_job is not None
        assert invalid_job.status == JobStatus.FAILED
        assert invalid_job.failure_code == "archive_invalid"
        assert invalid_job.failure_detail == "archive is not a valid ZIP file"


def test_worker_rechecks_inactive_participant_before_fetch_and_cancels_claim(app, tmp_path) -> None:
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as session:
        study = create_study(session, "WORK-REVOKE")
        user = create_user(session, "worker-revoked@example.test")
        participant, _ = create_participant(session, user, study, code="P-WORK-REVOKE")
        job_id, claim = _queue_archive(
            session, participant.id, storage, build_sample_archive(seed="revoked")
        )
        user.is_active = False
        session.commit()

    result = process_claimed_job(app.state.session_factory, storage, claim, allow_mock=True)

    assert result.status == JobStatus.CANCELLED
    with app.state.session_factory() as session:
        job = session.get(type(claim.job), job_id)
        current = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, sample_archive_date()
        )
        assert job is not None and job.failure_code == "collection_not_authorized"
        assert current is None


def test_worker_refuses_a_queued_synthetic_archive_when_demo_mode_is_disabled(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as session:
        study = create_study(session, "WORK-MODE-GUARD")
        user = create_user(session, "worker-mode-guard@example.test")
        participant, _ = create_participant(session, user, study, code="P-WORK-MODE-GUARD")
        job_id, claim = _queue_archive(
            session, participant.id, storage, build_sample_archive(seed="mode-guard")
        )
        session.commit()

    result = process_claimed_job(app.state.session_factory, storage, claim, allow_mock=False)
    assert result.status == JobStatus.FAILED
    with app.state.session_factory() as session:
        job = session.get(IngestionJob, job_id)
        assert job is not None
        assert job.failure_code == "provider_unavailable"
        assert "Synthetic archive import" in (job.failure_detail or "")


def test_mock_source_sync_uses_the_same_publication_path_and_updates_safe_status(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as session:
        study = create_study(session, "MOCK-WORK")
        user = create_user(session, "mock-worker@example.test")
        participant, _ = create_participant(session, user, study, code="P-MOCK-WORK")
        source = SourceConnection(
            participant_id=participant.id,
            provider=SourceProvider.MOCK,
            status=SourceConnectionStatus.ACTIVE,
            next_sync_at=datetime.now(UTC),
        )
        session.add(source)
        session.flush()
        job = create_source_sync_job(session, participant.id, source.id)
        claim = claim_next_job(session, now=datetime.now(UTC))
        assert claim is not None and claim.job_id == job.id
        source_id = source.id
        job_id = job.id
        session.commit()

    result = process_claimed_job(app.state.session_factory, storage, claim, allow_mock=True)
    assert result.status == JobStatus.SUCCEEDED

    with app.state.session_factory() as session:
        source = session.get(SourceConnection, source_id)
        job = session.get(IngestionJob, job_id)
        raw = session.scalar(
            select(RawContribution).where(RawContribution.source_connection_id == source_id)
        )
        current = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, sample_archive_date()
        )
        assert source is not None and source.last_synced_at is not None
        assert job is not None and job.status == JobStatus.SUCCEEDED
        assert raw is not None and raw.kind == ContributionKind.SOURCE_SYNC
        assert current is not None


def test_uploaded_manifest_identity_cannot_replace_an_independent_mock_connection(
    app, tmp_path
) -> None:
    """A source label is never trusted as a provider connection namespace."""

    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as session:
        study = create_study(session, "WORK-SOURCE-NAMESPACE")
        user = create_user(session, "worker-source-namespace@example.test")
        participant, _ = create_participant(session, user, study, code="P-WORK-SOURCE-NAMESPACE")
        source = SourceConnection(
            participant_id=participant.id,
            provider=SourceProvider.MOCK,
            status=SourceConnectionStatus.ACTIVE,
            next_sync_at=datetime.now(UTC),
        )
        session.add(source)
        session.flush()
        create_source_sync_job(session, participant.id, source.id)
        mock_claim = claim_next_job(session, now=datetime.now(UTC))
        assert mock_claim is not None
        participant_id = participant.id
        session.commit()

    assert (
        process_claimed_job(app.state.session_factory, storage, mock_claim, allow_mock=True).status
        == JobStatus.SUCCEEDED
    )

    archive = build_sample_archive(source="fieldwork-mock")
    with zipfile.ZipFile(io.BytesIO(archive)) as source_archive:
        manifest = source_archive.read("manifest.json")
        step = json.loads(source_archive.read("steps.ndjson"))
    step["start_time"] = "2026-03-18T09:00:00-07:00"
    step["end_time"] = "2026-03-18T09:30:00-07:00"
    step["source_revision"] = 2
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as altered_archive:
        altered_archive.writestr("manifest.json", manifest)
        altered_archive.writestr("steps.ndjson", json.dumps(step))
        altered_archive.writestr("heart-rate.ndjson", "")
        altered_archive.writestr("sleep.ndjson", "")

    with app.state.session_factory() as session:
        _, upload_claim = _queue_archive(session, participant_id, storage, payload.getvalue())
        session.commit()
    assert (
        process_claimed_job(
            app.state.session_factory, storage, upload_claim, allow_mock=True
        ).status
        == JobStatus.SUCCEEDED
    )

    with app.state.session_factory() as session:
        old = select_current_dataset(
            session, participant_id, PartitionMetric.STEPS, sample_archive_date()
        )
        newer_upload = select_current_dataset(
            session, participant_id, PartitionMetric.STEPS, date(2026, 3, 18)
        )
        assert old is not None
        assert newer_upload is not None and newer_upload.partition.provenance.value == "upload"


def test_worker_rechecks_a_source_disconnection_between_fetch_and_publication(
    app, tmp_path, monkeypatch
) -> None:
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as session:
        study = create_study(session, "MOCK-DISCONNECT")
        user = create_user(session, "mock-disconnect@example.test")
        participant, _ = create_participant(session, user, study, code="P-MOCK-DISCONNECT")
        source = SourceConnection(
            participant_id=participant.id,
            provider=SourceProvider.MOCK,
            status=SourceConnectionStatus.ACTIVE,
            next_sync_at=datetime.now(UTC),
        )
        session.add(source)
        session.flush()
        job = create_source_sync_job(session, participant.id, source.id)
        claim = claim_next_job(session, now=datetime.now(UTC))
        assert claim is not None and claim.job_id == job.id
        source_id = source.id
        job_id = job.id
        session.commit()

    original_heartbeat = worker_module._heartbeat

    def disconnect_before_publication(session_factory, claimed_job) -> None:
        with session_factory() as session:
            source = session.get(SourceConnection, source_id)
            assert source is not None
            source.status = SourceConnectionStatus.DISCONNECTED
            source.next_sync_at = None
            session.commit()
        original_heartbeat(session_factory, claimed_job)

    monkeypatch.setattr(worker_module, "_heartbeat", disconnect_before_publication)
    result = process_claimed_job(app.state.session_factory, storage, claim, allow_mock=True)
    assert result.status == JobStatus.CANCELLED

    with app.state.session_factory() as session:
        job = session.get(IngestionJob, job_id)
        current = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, sample_archive_date()
        )
        assert job is not None and job.failure_code == "collection_not_authorized"
        assert current is None


def test_due_mock_scheduler_only_queues_live_authorized_sources(app) -> None:
    now = datetime.now(UTC)
    with app.state.session_factory() as session:
        study = create_study(session, "MOCK-SCHEDULE")
        allowed_user = create_user(session, "mock-schedule-ok@example.test")
        allowed_participant, _ = create_participant(
            session, allowed_user, study, code="P-MOCK-SCHEDULE-OK"
        )
        denied_user = create_user(session, "mock-schedule-denied@example.test")
        denied_participant, _ = create_participant(
            session,
            denied_user,
            study,
            code="P-MOCK-SCHEDULE-DENIED",
            sharing=False,
        )
        allowed = SourceConnection(
            participant_id=allowed_participant.id,
            provider=SourceProvider.MOCK,
            status=SourceConnectionStatus.ACTIVE,
            next_sync_at=now,
        )
        denied = SourceConnection(
            participant_id=denied_participant.id,
            provider=SourceProvider.MOCK,
            status=SourceConnectionStatus.ACTIVE,
            next_sync_at=now,
        )
        session.add_all([allowed, denied])
        session.flush()
        allowed_id = allowed.id
        denied_id = denied.id
        session.commit()

    assert schedule_due_mock_sources(app.state.session_factory, now=now, allow_mock=False) == 0
    assert (
        schedule_due_mock_sources(
            app.state.session_factory,
            now=now,
            allow_mock=True,
            interval=timedelta(hours=12),
        )
        == 1
    )

    with app.state.session_factory() as session:
        allowed = session.get(SourceConnection, allowed_id)
        denied = session.get(SourceConnection, denied_id)
        allowed_jobs = list(
            session.scalars(
                select(IngestionJob).where(IngestionJob.source_connection_id == allowed_id)
            )
        )
        denied_jobs = list(
            session.scalars(
                select(IngestionJob).where(IngestionJob.source_connection_id == denied_id)
            )
        )
        assert allowed is not None and allowed.next_sync_at == now + timedelta(hours=12)
        assert denied is not None and denied.next_sync_at == now + timedelta(hours=12)
        assert denied.last_error_code == "collection_not_authorized"
        assert len(allowed_jobs) == 1 and allowed_jobs[0].status == JobStatus.QUEUED
        assert denied_jobs == []


def test_due_mock_scheduler_rechecks_each_restored_collection_requirement(app) -> None:
    """Active mock sources retry authorization on a bounded cadence after a denial."""

    now = datetime.now(UTC)
    interval = timedelta(hours=6)
    records: list[tuple[str, UUID, UUID, UUID, UUID]] = []
    with app.state.session_factory() as session:
        for requirement in ("user", "study", "consent", "sharing"):
            study = create_study(session, f"RECHECK-{requirement.upper()}")
            user = create_user(session, f"recheck-{requirement}@example.test")
            participant, enrollment = create_participant(
                session, user, study, code=f"P-RECHECK-{requirement.upper()}"
            )
            source = SourceConnection(
                participant_id=participant.id,
                provider=SourceProvider.MOCK,
                status=SourceConnectionStatus.ACTIVE,
                next_sync_at=now,
            )
            session.add(source)
            session.flush()
            if requirement == "user":
                user.is_active = False
            elif requirement == "study":
                study.is_active = False
            elif requirement == "consent":
                session.add(
                    ConsentRecord(
                        enrollment_id=enrollment.id,
                        revision=2,
                        document_version="demo-nonproduction-v1",
                        status=ConsentStatus.WITHDRAWN,
                    )
                )
            else:
                enrollment.sharing_enabled = False
            records.append((requirement, user.id, study.id, enrollment.id, source.id))
        session.commit()

    assert (
        schedule_due_mock_sources(
            app.state.session_factory, now=now, allow_mock=True, interval=interval
        )
        == 0
    )
    with app.state.session_factory() as session:
        for _, _, _, _, source_id in records:
            source = session.get(SourceConnection, source_id)
            assert source is not None
            assert source.next_sync_at == now + interval
            assert source.last_error_code == "collection_not_authorized"
    assert (
        schedule_due_mock_sources(
            app.state.session_factory,
            now=now + timedelta(minutes=1),
            allow_mock=True,
            interval=interval,
        )
        == 0
    )

    with app.state.session_factory() as session:
        for requirement, user_id, study_id, enrollment_id, _ in records:
            if requirement == "user":
                user = session.get(User, user_id)
                assert user is not None
                user.is_active = True
            elif requirement == "study":
                study = session.get(Study, study_id)
                assert study is not None
                study.is_active = True
            elif requirement == "consent":
                session.add(
                    ConsentRecord(
                        enrollment_id=enrollment_id,
                        revision=3,
                        document_version="demo-nonproduction-v1",
                        status=ConsentStatus.GRANTED,
                    )
                )
            else:
                enrollment = session.get(Enrollment, enrollment_id)
                assert enrollment is not None
                enrollment.sharing_enabled = True
        session.commit()

    assert (
        schedule_due_mock_sources(
            app.state.session_factory, now=now + interval, allow_mock=True, interval=interval
        )
        == 4
    )
    with app.state.session_factory() as session:
        for _, _, _, _, source_id in records:
            source = session.get(SourceConnection, source_id)
            assert source is not None
            assert source.last_error_code is None
            jobs = list(
                session.scalars(
                    select(IngestionJob).where(IngestionJob.source_connection_id == source_id)
                )
            )
            assert len(jobs) == 1 and jobs[0].status == JobStatus.QUEUED


def test_due_mock_scheduler_leaves_a_source_disconnected_during_auth_untouched(
    app, monkeypatch
) -> None:
    """A fresh source lock wins over the stale due-candidate list."""

    now = datetime.now(UTC)
    with app.state.session_factory() as session:
        study = create_study(session, "DISCONNECT-RACE")
        user = create_user(session, "disconnect-race@example.test")
        participant, _ = create_participant(
            session, user, study, code="P-DISCONNECT-RACE", sharing=False
        )
        source = SourceConnection(
            participant_id=participant.id,
            provider=SourceProvider.MOCK,
            status=SourceConnectionStatus.ACTIVE,
            next_sync_at=now,
        )
        session.add(source)
        session.flush()
        source_id = source.id
        session.commit()

    original_authorize = worker_module.assert_collection_authorized

    def disconnect_before_authorization(db, participant_id):
        with app.state.session_factory() as concurrent:
            current = concurrent.get(SourceConnection, source_id)
            assert current is not None
            current.status = SourceConnectionStatus.DISCONNECTED
            current.disconnected_at = now
            current.next_sync_at = None
            current.last_error_code = "source_disconnected"
            concurrent.commit()
        return original_authorize(db, participant_id)

    monkeypatch.setattr(
        worker_module, "assert_collection_authorized", disconnect_before_authorization
    )

    assert (
        schedule_due_mock_sources(
            app.state.session_factory, now=now, allow_mock=True, interval=timedelta(hours=6)
        )
        == 0
    )
    with app.state.session_factory() as session:
        source = session.get(SourceConnection, source_id)
        assert source is not None
        assert source.status == SourceConnectionStatus.DISCONNECTED
        assert source.next_sync_at is None
        assert source.last_error_code == "source_disconnected"


def test_worker_marks_corrupt_zip_member_as_final_archive_error(app, tmp_path) -> None:
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as session:
        study = create_study(session, "CRC")
        user = create_user(session, "crc@example.test")
        participant, _ = create_participant(session, user, study, code="P-CRC")
        archive = bytearray(build_sample_archive())
        central_directory = archive.index(b"PK\x01\x02")
        crc = struct.unpack_from("<I", archive, central_directory + 16)[0]
        struct.pack_into("<I", archive, central_directory + 16, crc ^ 1)
        job_id, claim = _queue_archive(session, participant.id, storage, bytes(archive))
        session.commit()

    result = process_claimed_job(app.state.session_factory, storage, claim, allow_mock=True)

    assert result.status == JobStatus.FAILED
    assert result.failure_code == "archive_invalid"
    with app.state.session_factory() as session:
        job = session.get(IngestionJob, job_id)
        assert job is not None
        assert job.status == JobStatus.FAILED
        assert job.failure_code == "archive_invalid"
        assert job.failure_detail == "manifest.json: archive member is corrupt or unreadable"
