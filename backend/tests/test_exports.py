from __future__ import annotations

import csv
import hashlib
import json
import zipfile
from datetime import UTC, date, datetime, timedelta
from io import BytesIO

import pytest
from sqlalchemy import select

import app.exports as exports_module
from app.config import Settings
from app.exports import (
    ExportAuthorizationError,
    _capture_export_snapshot,
    claim_next_export_job,
    create_export_job,
    process_claimed_export_job,
)
from app.jobs import create_import_job
from app.models import (
    ContributionKind,
    CurrentSleepSession,
    ExportAttempt,
    ExportInputRevision,
    ExportJob,
    ExportResolution,
    IngestionJob,
    JobStatus,
    MetricName,
    ProvenanceKind,
    RawContribution,
    SleepSessionRevision,
    SleepStageRevision,
    SleepStagesStatus,
    SleepType,
)
from app.publication import publish_demo_daily_summary
from app.storage import PrivateStorage
from app.worker import run_worker_once

from .conftest import create_participant, create_study, create_user, grant_researcher


def test_daily_export_uses_a_private_immutable_snapshot_and_hashes_each_file(app, tmp_path) -> None:
    first = date(2025, 1, 1)
    second = date(2025, 1, 2)
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as db:
        study = create_study(db, "EXPORT")
        researcher = create_user(db, "researcher-export@example.test")
        patient = create_user(db, "patient-export@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-EXPORT")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, first, value_integer=0, observed_count=1
        )
        export = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=first,
            end_date=second,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        export_id = export.id
        db.commit()

    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()

    result = process_claimed_export_job(app.state.session_factory, storage, claim)
    assert result.status == JobStatus.SUCCEEDED

    with app.state.session_factory() as db:
        job = db.get(ExportJob, export_id)
        assert job is not None
        assert job.status == JobStatus.SUCCEEDED
        assert job.artifact_relative_path is not None
        payload = storage.read_bytes(job.artifact_relative_path)
        assert job.artifact_digest == hashlib.sha256(payload).hexdigest()
        assert job.artifact_size_bytes == len(payload)
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            assert archive.namelist() == ["daily.csv", "input-inventory.csv", "manifest.json"]
            daily = archive.read("daily.csv").decode()
            assert "P-EXPORT" in daily
            assert ",0," in daily
            assert "patient-export@example.test" not in daily
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["participant_codes"] == ["P-EXPORT"]
            assert manifest["warnings"] == ["daily-only history has no source-resolution rows"]
            assert manifest["provenance"]["input_provenance_categories"] == ["demo_summary"]
            inventory_header = archive.read("input-inventory.csv").decode().splitlines()[0]
            assert "synthetic_status" in inventory_header
            for filename, expected in manifest["files"].items():
                assert hashlib.sha256(archive.read(filename)).hexdigest() == expected["sha256"]
        db.commit()


def test_export_fails_as_a_whole_when_selected_sharing_is_revoked_before_generation(
    app, tmp_path
) -> None:
    local_day = date(2025, 1, 1)
    with app.state.session_factory() as db:
        study = create_study(db, "REVOKEEXPORT")
        researcher = create_user(db, "researcher-revoke-export@example.test")
        patient = create_user(db, "patient-revoke-export@example.test")
        grant_researcher(db, researcher, study)
        participant, enrollment = create_participant(db, patient, study, code="P-REVOKEEXPORT")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=10, observed_count=1
        )
        job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        job_id = job.id
        db.commit()

    with app.state.session_factory() as db:
        current = db.get(type(enrollment), enrollment.id)
        assert current is not None
        current.sharing_enabled = False
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()

    result = process_claimed_export_job(app.state.session_factory, PrivateStorage(tmp_path), claim)
    assert result.status == JobStatus.FAILED
    assert result.failure_code == "export_not_authorized"

    with app.state.session_factory() as db:
        job = db.get(ExportJob, job_id)
        assert job is not None
        assert job.status == JobStatus.FAILED
        assert job.artifact_relative_path is None
        db.commit()


def test_export_request_rejects_a_cross_study_participant(app) -> None:
    with app.state.session_factory() as db:
        selected = create_study(db, "SELECTED")
        other = create_study(db, "OTHEREXPORT")
        researcher = create_user(db, "researcher-cross-export@example.test")
        grant_researcher(db, researcher, selected)
        participant, _ = create_participant(
            db,
            create_user(db, "patient-cross-export@example.test"),
            other,
            code="P-CROSS-EXPORT",
        )
        with pytest.raises(ExportAuthorizationError):
            create_export_job(
                db,
                researcher,
                selected.id,
                participant_ids=(participant.id,),
                start_date=date(2025, 1, 1),
                end_date=date(2025, 1, 1),
                measures=(MetricName.STEPS,),
                resolution=ExportResolution.DAILY,
            )
        db.rollback()


def test_shared_worker_claims_export_when_no_ingestion_job_is_due(app, tmp_path) -> None:
    local_day = date(2025, 1, 1)
    with app.state.session_factory() as db:
        study = create_study(db, "WORKEREXPORT")
        researcher = create_user(db, "researcher-worker-export@example.test")
        patient = create_user(db, "patient-worker-export@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-WORKEREXPORT")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=1, observed_count=1
        )
        job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        job_id = job.id
        db.commit()

    settings = Settings(
        database_url=app.state.settings.database_url,
        app_env="test",
        allowed_origins=["http://testserver"],
        public_web_origin="http://testserver",
        cookie_secure=False,
        private_storage_root=str(tmp_path),
    )
    result = run_worker_once(settings, schedule_sources=False)
    assert result is not None
    assert result.job_id == job_id
    assert result.status == JobStatus.SUCCEEDED


def test_shared_worker_claims_the_oldest_due_job_across_both_queues(app, tmp_path) -> None:
    local_day = date(2025, 1, 2)
    queued_at = datetime.now(UTC)
    with app.state.session_factory() as db:
        study = create_study(db, "WORKERFAIR")
        researcher = create_user(db, "researcher-worker-fair@example.test")
        patient = create_user(db, "patient-worker-fair@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-WORKERFAIR")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=1, observed_count=1
        )
        export = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        export.created_at = queued_at - timedelta(seconds=2)
        export.next_run_at = queued_at - timedelta(seconds=1)
        raw = RawContribution(
            participant_id=participant.id,
            kind=ContributionKind.UPLOAD,
            content_digest="f" * 64,
            relative_path="raw/queued-after-export.zip",
            source_label="fixture",
            parser_version="fitbit-research-export/v1",
        )
        db.add(raw)
        db.flush()
        ingestion = create_import_job(db, participant.id, raw, requested_by_user_id=patient.id)
        ingestion.created_at = queued_at
        ingestion.next_run_at = queued_at - timedelta(seconds=1)
        export_id = export.id
        ingestion_id = ingestion.id
        db.commit()

    settings = Settings(
        database_url=app.state.settings.database_url,
        app_env="test",
        allowed_origins=["http://testserver"],
        public_web_origin="http://testserver",
        cookie_secure=False,
        private_storage_root=str(tmp_path),
    )
    result = run_worker_once(settings, schedule_sources=False)
    assert result is not None
    assert result.job_id == export_id
    assert result.status == JobStatus.SUCCEEDED
    with app.state.session_factory() as db:
        queued_ingestion = db.get(IngestionJob, ingestion_id)
        assert queued_ingestion is not None and queued_ingestion.status == JobStatus.QUEUED


def test_stale_export_claim_cannot_publish_over_a_reclaimed_attempt(app, tmp_path) -> None:
    local_day = date(2025, 1, 3)
    with app.state.session_factory() as db:
        study = create_study(db, "EXPORTFENCE")
        researcher = create_user(db, "researcher-export-fence@example.test")
        patient = create_user(db, "patient-export-fence@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-EXPORTFENCE")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=5, observed_count=1
        )
        job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        job_id = job.id
        db.commit()

    # Claim at a controlled future instant so the just-created job is due, then
    # advance that same clock past the first lease for the replacement claim.
    first_claimed_at = datetime.now(UTC) + timedelta(seconds=1)
    with app.state.session_factory() as db:
        first = claim_next_export_job(db, now=first_claimed_at, lease_seconds=1)
        assert first is not None and first.job_id == job_id
        db.commit()
    with app.state.session_factory() as db:
        replacement = claim_next_export_job(
            db,
            now=first_claimed_at + timedelta(seconds=2),
            lease_seconds=120,
        )
        assert replacement is not None and replacement.job_id == job_id
        assert replacement.claim_token != first.claim_token
        db.commit()

    stale = process_claimed_export_job(app.state.session_factory, PrivateStorage(tmp_path), first)
    assert stale.status is None
    assert stale.failure_code == "claim_lost"
    completed = process_claimed_export_job(
        app.state.session_factory,
        PrivateStorage(tmp_path),
        replacement,
    )
    assert completed.status == JobStatus.SUCCEEDED

    with app.state.session_factory() as db:
        job = db.get(ExportJob, job_id)
        attempts = list(
            db.scalars(
                select(ExportAttempt)
                .where(ExportAttempt.export_job_id == job_id)
                .order_by(ExportAttempt.attempt_number)
            )
        )
        assert job is not None and job.status == JobStatus.SUCCEEDED
        assert job.artifact_relative_path is not None
        assert [attempt.outcome for attempt in attempts] == ["lease_expired", "succeeded"]


def test_snapshot_is_immutable_after_later_daily_current_revision(app, tmp_path) -> None:
    local_day = date(2025, 2, 1)
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as db:
        study = create_study(db, "SNAPSHOTDAILY")
        researcher = create_user(db, "researcher-snapshot-daily@example.test")
        patient = create_user(db, "patient-snapshot-daily@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-SNAPSHOT-DAILY")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=3, observed_count=1
        )
        job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        job_id = job.id
        db.commit()

    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()
    _capture_export_snapshot(app.state.session_factory, claim)

    with app.state.session_factory() as db:
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=99, observed_count=1
        )
        db.commit()

    result = process_claimed_export_job(app.state.session_factory, storage, claim)
    assert result.status == JobStatus.SUCCEEDED
    with app.state.session_factory() as db:
        job = db.get(ExportJob, job_id)
        assert job is not None and job.artifact_relative_path is not None
        with zipfile.ZipFile(BytesIO(storage.read_bytes(job.artifact_relative_path))) as archive:
            assert ",3," in archive.read("daily.csv").decode()
            assert ",99," not in archive.read("daily.csv").decode()


def test_empty_snapshot_is_not_recaptured_after_later_import(app, tmp_path) -> None:
    local_day = date(2025, 2, 2)
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as db:
        study = create_study(db, "SNAPSHOTEMPTY")
        researcher = create_user(db, "researcher-snapshot-empty@example.test")
        patient = create_user(db, "patient-snapshot-empty@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-SNAPSHOT-EMPTY")
        job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        job_id = job.id
        db.commit()

    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()
    _capture_export_snapshot(app.state.session_factory, claim)

    with app.state.session_factory() as db:
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=8, observed_count=1
        )
        db.commit()

    result = process_claimed_export_job(app.state.session_factory, storage, claim)
    assert result.status == JobStatus.SUCCEEDED
    with app.state.session_factory() as db:
        job = db.get(ExportJob, job_id)
        assert job is not None and job.artifact_relative_path is not None
        assert job.snapshot_at is not None
        assert db.query(ExportInputRevision).filter_by(export_job_id=job.id).count() == 0
        with zipfile.ZipFile(BytesIO(storage.read_bytes(job.artifact_relative_path))) as archive:
            assert archive.read("daily.csv").decode().splitlines() == [
                "participant_code,local_date,metric,value_integer,value_decimal,"
                "observed_count,raw_observation_count,provenance,synthetic_status,"
                "summary_revision_id"
            ]


def test_detail_sleep_exports_canonical_lineage_and_enforces_stage_limit(
    app, monkeypatch, tmp_path
) -> None:
    local_day = date(2025, 2, 3)
    start = datetime(2025, 2, 3, 7, tzinfo=UTC)
    with app.state.session_factory() as db:
        study = create_study(db, "EXPORTSLEEP")
        researcher = create_user(db, "researcher-export-sleep@example.test")
        patient = create_user(db, "patient-export-sleep@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-EXPORT-SLEEP")
        revision = SleepSessionRevision(
            participant_id=participant.id,
            source_origin="private-source-origin",
            source_key="private-source-key",
            revision=1,
            source_revision=1,
            semantic_digest="b" * 64,
            start_time_utc=start,
            end_time_utc=start + timedelta(hours=8),
            start_offset_seconds=-28_800,
            end_offset_seconds=-28_800,
            end_local_date=local_day,
            sleep_type=SleepType.STAGES,
            processed=True,
            stages_status=SleepStagesStatus.AVAILABLE,
            summary={"asleep_minutes": 420},
            provenance=ProvenanceKind.MOCK,
            input_lineage=[{"provenance": "mock", "raw_contribution_id": None}],
        )
        db.add(revision)
        db.flush()
        db.add(
            SleepStageRevision(
                session_revision_id=revision.id,
                position=0,
                start_time_utc=start,
                end_time_utc=start + timedelta(hours=8),
                start_offset_seconds=-28_800,
                end_offset_seconds=-28_800,
                stage_type="light",
            )
        )
        db.add(
            CurrentSleepSession(
                participant_id=participant.id,
                source_origin=revision.source_origin,
                source_key=revision.source_key,
                session_revision_id=revision.id,
            )
        )
        peer = SleepSessionRevision(
            participant_id=participant.id,
            source_origin="private-peer-origin",
            source_key="private-peer-key",
            revision=1,
            source_revision=1,
            semantic_digest="c" * 64,
            start_time_utc=start,
            end_time_utc=start + timedelta(hours=8),
            start_offset_seconds=-28_800,
            end_offset_seconds=-28_800,
            end_local_date=local_day,
            sleep_type=SleepType.STAGES,
            processed=True,
            stages_status=SleepStagesStatus.AVAILABLE,
            summary={"asleep_minutes": 420},
            provenance=ProvenanceKind.MOCK,
            input_lineage=[{"provenance": "mock", "raw_contribution_id": None}],
        )
        db.add(peer)
        db.flush()
        db.add(
            CurrentSleepSession(
                participant_id=participant.id,
                source_origin=peer.source_origin,
                source_key=peer.source_key,
                session_revision_id=peer.id,
            )
        )
        job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.SLEEP,),
            resolution=ExportResolution.DETAIL,
        )
        job_id = job.id
        db.commit()

    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()
    result = process_claimed_export_job(app.state.session_factory, PrivateStorage(tmp_path), claim)
    assert result.status == JobStatus.SUCCEEDED
    with app.state.session_factory() as db:
        job = db.get(ExportJob, job_id)
        assert job is not None and job.artifact_relative_path is not None
        artifact = PrivateStorage(tmp_path).read_bytes(job.artifact_relative_path)
        with zipfile.ZipFile(BytesIO(artifact)) as archive:
            assert "sleep-sessions.csv" in archive.namelist()
            assert "sleep-stages.csv" in archive.namelist()
            assert "private-source-key" not in archive.read("input-inventory.csv").decode()
            inventory = archive.read("input-inventory.csv").decode()
            assert str(revision.id) in inventory
            assert "mock,synthetic" in inventory
            contributor = next(
                row
                for row in csv.DictReader(inventory.splitlines())
                if row["input_kind"] == "sleep_contributing_revision"
                and row["immutable_revision_id"] == str(peer.id)
            )
            assert contributor["input_digest"] == peer.semantic_digest

    monkeypatch.setattr(exports_module, "MAX_DETAIL_SLEEP_STAGES", 0)
    with app.state.session_factory() as db:
        retry_job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.SLEEP,),
            resolution=ExportResolution.DETAIL,
        )
        db.commit()
    with app.state.session_factory() as db:
        limit_claim = claim_next_export_job(db)
        assert limit_claim is not None
        db.commit()
    limited = process_claimed_export_job(
        app.state.session_factory, PrivateStorage(tmp_path), limit_claim
    )
    assert limited.status == JobStatus.FAILED
    assert limited.failure_code == "export_invalid"
    with app.state.session_factory() as db:
        failed = db.get(ExportJob, retry_job.id)
        assert failed is not None and failed.artifact_relative_path is None


def test_export_csv_neutralizes_formula_text_and_heartbeats_while_writing(
    app, monkeypatch, tmp_path
) -> None:
    first = date(2025, 2, 4)
    second = date(2025, 2, 5)
    with app.state.session_factory() as db:
        study = create_study(db, "EXPORTFORMULA")
        researcher = create_user(db, "researcher-export-formula@example.test")
        patient = create_user(db, "patient-export-formula@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="=P-EXPORT-FORMULA")
        for local_day in (first, second):
            publish_demo_daily_summary(
                db, participant.id, MetricName.STEPS, local_day, value_integer=1, observed_count=1
            )
        create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=first,
            end_date=second,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        db.commit()
    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()

    calls = 0
    original_heartbeat = exports_module._heartbeat

    def tracked_heartbeat(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_heartbeat(*args, **kwargs)

    monkeypatch.setattr(exports_module, "_heartbeat", tracked_heartbeat)
    monkeypatch.setattr(exports_module, "EXPORT_HEARTBEAT_ROW_INTERVAL", 1)
    result = process_claimed_export_job(app.state.session_factory, PrivateStorage(tmp_path), claim)
    assert result.status == JobStatus.SUCCEEDED
    assert calls >= 3  # Snapshot plus periodic rows/member completion.
    with app.state.session_factory() as db:
        completed = db.get(ExportJob, claim.job_id)
        assert completed is not None and completed.artifact_relative_path is not None
        with zipfile.ZipFile(
            BytesIO(PrivateStorage(tmp_path).read_bytes(completed.artifact_relative_path))
        ) as archive:
            assert "'=P-EXPORT-FORMULA" in archive.read("daily.csv").decode()
