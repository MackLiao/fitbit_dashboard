from __future__ import annotations

import csv
import hashlib
import json
import zipfile
from datetime import UTC, date, datetime, timedelta
from io import BytesIO, StringIO

import pytest
from sqlalchemy import select

import app.exports as exports_module
from app.config import Settings
from app.exports import (
    ExportAuthorizationError,
    _capture_export_snapshot,
    claim_next_export_job,
    create_export_job,
    fail_export_claim,
    process_claimed_export_job,
)
from app.ingestion import ARCHIVE_FORMAT, build_sample_archive, sample_archive_date
from app.jobs import claim_next_job, create_import_job
from app.models import (
    ContributionKind,
    CurrentDailySummary,
    CurrentSleepSession,
    DailySummaryRevision,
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
from app.publication import publish_contribution, publish_demo_daily_summary
from app.research import sleep_sessions
from app.storage import PrivateStorage
from app.worker import process_claimed_job, run_worker_once

from .conftest import create_participant, create_study, create_user, grant_researcher
from .test_publication import _claim, _contribution, _sleep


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


def test_detail_sleep_export_uses_stage_duration_fallback_and_keeps_pending_unknown(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    complete_day = date(2026, 5, 10)
    pending_day = complete_day + timedelta(days=1)
    with app.state.session_factory() as db:
        study = create_study(db, "EXPORTSLEEPDURATION")
        researcher = create_user(db, "export-sleep-researcher@example.test")
        patient = create_user(db, "export-sleep-patient@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-EXPORT-SLEEP")
        complete_claim = _claim(db, participant.id, storage, "export-sleep-complete")
        publish_contribution(
            db,
            storage,
            complete_claim,
            _contribution(sleep=(_sleep(complete_day, key="complete", summary=None),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        pending_claim = _claim(db, participant.id, storage, "export-sleep-pending")
        publish_contribution(
            db,
            storage,
            pending_claim,
            _contribution(
                sleep=(
                    _sleep(
                        pending_day,
                        key="pending",
                        processed=False,
                        stages_status="pending",
                        summary=None,
                    ),
                )
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=complete_day,
            end_date=pending_day,
            measures=(MetricName.SLEEP,),
            resolution=ExportResolution.DETAIL,
        )
        job_id = job.id
        db.commit()

    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()
    assert (
        process_claimed_export_job(app.state.session_factory, storage, claim).status
        == JobStatus.SUCCEEDED
    )

    with app.state.session_factory() as db:
        job = db.get(ExportJob, job_id)
        assert job is not None and job.artifact_relative_path is not None
        with zipfile.ZipFile(BytesIO(storage.read_bytes(job.artifact_relative_path))) as archive:
            daily = {
                row["local_date"]: row
                for row in csv.DictReader(StringIO(archive.read("daily.csv").decode()))
            }
            sleep = {
                row["end_local_date"]: row
                for row in csv.DictReader(StringIO(archive.read("sleep-sessions.csv").decode()))
            }

    assert daily[complete_day.isoformat()]["value_decimal"] == "480.0000"
    assert sleep[complete_day.isoformat()]["asleep_minutes"] == "480.0000"
    assert daily[pending_day.isoformat()]["value_decimal"] == ""
    assert sleep[pending_day.isoformat()]["asleep_minutes"] == ""


def test_supported_synthetic_upload_retains_raw_lineage_and_synthetic_status(app, tmp_path) -> None:
    """A synthetic archive stays labeled by its content, not just its upload transport."""

    storage = PrivateStorage(tmp_path)
    payload = build_sample_archive()
    stored = storage.write_raw(payload, suffix=".zip")
    with app.state.session_factory() as db:
        study = create_study(db, "SYNTHETICEXPORT")
        researcher = create_user(db, "researcher-synthetic-export@example.test")
        patient = create_user(db, "patient-synthetic-export@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-SYNTHETICEXPORT")
        raw = RawContribution(
            participant_id=participant.id,
            kind=ContributionKind.UPLOAD,
            content_digest=stored.content_digest,
            relative_path=stored.relative_path,
            source_label="fieldwork-sample",
            parser_version=ARCHIVE_FORMAT,
        )
        db.add(raw)
        db.flush()
        raw_id = raw.id
        create_import_job(db, participant.id, raw, requested_by_user_id=patient.id)
        db.commit()

    with app.state.session_factory() as db:
        ingestion_claim = claim_next_job(db)
        assert ingestion_claim is not None
        db.commit()
    assert (
        process_claimed_job(
            app.state.session_factory,
            storage,
            ingestion_claim,
            allow_mock=True,
        ).status
        == JobStatus.SUCCEEDED
    )

    with app.state.session_factory() as db:
        persisted_raw = db.get(RawContribution, raw_id)
        assert persisted_raw is not None and persisted_raw.is_synthetic is True
        sleep_rows = sleep_sessions(
            db,
            researcher,
            participant.id,
            start_date=sample_archive_date(),
            end_date=sample_archive_date(),
            study_id=study.id,
        )
        assert [(row.synthetic, row.synthetic_status) for row in sleep_rows] == [
            (True, "synthetic")
        ]
        export = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=sample_archive_date(),
            end_date=sample_archive_date(),
            measures=tuple(MetricName),
            resolution=ExportResolution.DETAIL,
        )
        export_id = export.id
        db.commit()
    with app.state.session_factory() as db:
        export_claim = claim_next_export_job(db)
        assert export_claim is not None
        db.commit()
    assert (
        process_claimed_export_job(app.state.session_factory, storage, export_claim).status
        == JobStatus.SUCCEEDED
    )

    with app.state.session_factory() as db:
        completed = db.get(ExportJob, export_id)
        assert completed is not None and completed.artifact_relative_path is not None
        with zipfile.ZipFile(
            BytesIO(storage.read_bytes(completed.artifact_relative_path))
        ) as archive:
            daily = list(csv.DictReader(StringIO(archive.read("daily.csv").decode())))
            manifest = json.loads(archive.read("manifest.json"))
            inventory = list(csv.DictReader(StringIO(archive.read("input-inventory.csv").decode())))
        assert {row["synthetic_status"] for row in daily} == {"synthetic"}
        assert manifest["calculation_version"] == "fieldwork-current-v2-utc-duration"
        assert manifest["calculation_notes"]["sleep_duration"] == (
            "staged sleep elapsed durations are calculated from UTC-normalized instants"
        )
        assert manifest["provenance"]["synthetic_statuses"] == ["synthetic"]
        raw_lineage_rows = {
            row["input_kind"]: json.loads(row["source_lineage_json"])
            for row in inventory
            if row["input_kind"]
            in {
                "daily_summary",
                "dataset_partition",
                "sleep_session",
                "sleep_contributing_revision",
            }
        }
        assert set(raw_lineage_rows) == {
            "daily_summary",
            "dataset_partition",
            "sleep_session",
            "sleep_contributing_revision",
        }
        assert all(
            stored.content_digest in {entry["content_digest"] for entry in lineage}
            for lineage in raw_lineage_rows.values()
        )
        assert all("fieldwork-sample" not in json.dumps(row) for row in inventory)


def test_export_snapshot_reports_mixed_synthetic_source_lineage(app, tmp_path) -> None:
    """A merged immutable summary keeps both raw classifications in its frozen inventory."""

    local_day = date(2025, 3, 4)
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as db:
        study = create_study(db, "MIXEDSYNTHETIC")
        researcher = create_user(db, "researcher-mixed-synthetic@example.test")
        patient = create_user(db, "patient-mixed-synthetic@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-MIXEDSYNTHETIC")
        synthetic_raw = RawContribution(
            participant_id=participant.id,
            kind=ContributionKind.UPLOAD,
            content_digest="1" * 64,
            relative_path="raw/synthetic.zip",
            source_label="private-synthetic-label",
            parser_version=ARCHIVE_FORMAT,
            is_synthetic=True,
        )
        non_synthetic_raw = RawContribution(
            participant_id=participant.id,
            kind=ContributionKind.SOURCE_SYNC,
            content_digest="2" * 64,
            relative_path="raw/non-synthetic.zip",
            source_label="private-non-synthetic-label",
            parser_version=ARCHIVE_FORMAT,
            is_synthetic=False,
        )
        db.add_all((synthetic_raw, non_synthetic_raw))
        db.flush()
        summary = DailySummaryRevision(
            participant_id=participant.id,
            metric=MetricName.STEPS,
            local_date=local_day,
            revision=1,
            value_integer=42,
            observed_count=2,
            raw_observation_count=2,
            provenance=ProvenanceKind.MIXED,
            input_lineage=[
                {
                    "provenance": ProvenanceKind.UPLOAD.value,
                    "raw_contribution_id": str(synthetic_raw.id),
                },
                {
                    "provenance": ProvenanceKind.GOOGLE_HEALTH.value,
                    "raw_contribution_id": str(non_synthetic_raw.id),
                },
            ],
        )
        db.add(summary)
        db.flush()
        db.add(
            CurrentDailySummary(
                participant_id=participant.id,
                metric=MetricName.STEPS,
                local_date=local_day,
                summary_revision_id=summary.id,
            )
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
        export_id = export.id
        db.commit()

    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()
    assert (
        process_claimed_export_job(app.state.session_factory, storage, claim).status
        == JobStatus.SUCCEEDED
    )

    with app.state.session_factory() as db:
        completed = db.get(ExportJob, export_id)
        assert completed is not None and completed.artifact_relative_path is not None
        with zipfile.ZipFile(
            BytesIO(storage.read_bytes(completed.artifact_relative_path))
        ) as archive:
            daily = list(csv.DictReader(StringIO(archive.read("daily.csv").decode())))
            inventory = list(csv.DictReader(StringIO(archive.read("input-inventory.csv").decode())))
            manifest = json.loads(archive.read("manifest.json"))
        source_lineage = json.loads(
            next(
                row["source_lineage_json"]
                for row in inventory
                if row["input_kind"] == "daily_summary"
            )
        )
        assert daily[0]["synthetic_status"] == "mixed"
        assert manifest["provenance"]["input_provenance_categories"] == [
            "google_health",
            "upload",
        ]
        assert manifest["provenance"]["derived_input_provenance_categories"] == ["mixed"]
        assert manifest["provenance"]["synthetic_statuses"] == ["mixed"]
        assert {item["content_digest"] for item in source_lineage} == {
            synthetic_raw.content_digest,
            non_synthetic_raw.content_digest,
        }
        assert {item["synthetic"] for item in source_lineage} == {True, False}
        assert "private-synthetic-label" not in json.dumps(source_lineage)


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


def test_shared_worker_keeps_created_order_across_due_retries_and_queues(app, tmp_path) -> None:
    local_day = date(2025, 1, 2)
    queued_at = datetime.now(UTC) - timedelta(minutes=1)
    with app.state.session_factory() as db:
        study = create_study(db, "WORKERFAIR")
        researcher = create_user(db, "researcher-worker-fair@example.test")
        patient = create_user(db, "patient-worker-fair@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-WORKERFAIR")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=1, observed_count=1
        )
        older_export = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        older_export.created_at = queued_at - timedelta(seconds=100)
        older_export.next_run_at = queued_at
        first_claim = claim_next_export_job(db, now=queued_at)
        assert first_claim is not None and first_claim.job_id == older_export.id
        retried = fail_export_claim(
            db,
            first_claim,
            code="transient_fixture",
            transient=True,
            now=queued_at,
        )
        assert retried.next_run_at == queued_at + timedelta(seconds=5)
        newer_export = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        newer_export.created_at = queued_at - timedelta(seconds=10)
        newer_export.next_run_at = queued_at + timedelta(seconds=4)
        raw = RawContribution(
            participant_id=participant.id,
            kind=ContributionKind.UPLOAD,
            content_digest="f" * 64,
            relative_path="raw/queued-after-export.zip",
            source_label="fixture",
            parser_version="fitbit-research-export/v1",
            is_synthetic=True,
        )
        db.add(raw)
        db.flush()
        ingestion = create_import_job(db, participant.id, raw, requested_by_user_id=patient.id)
        ingestion.created_at = queued_at - timedelta(seconds=50)
        ingestion.next_run_at = queued_at + timedelta(seconds=3)
        export_id = older_export.id
        ingestion_id = ingestion.id
        newer_export_id = newer_export.id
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
        queued_newer_export = db.get(ExportJob, newer_export_id)
        assert queued_newer_export is not None and queued_newer_export.status == JobStatus.QUEUED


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
        source_raw = RawContribution(
            participant_id=participant.id,
            kind=ContributionKind.SOURCE_SYNC,
            content_digest="d" * 64,
            relative_path="raw/private-sleep-source.zip",
            source_label="private-sleep-source-label",
            parser_version=ARCHIVE_FORMAT,
            is_synthetic=True,
        )
        peer_raw = RawContribution(
            participant_id=participant.id,
            kind=ContributionKind.SOURCE_SYNC,
            content_digest="e" * 64,
            relative_path="raw/private-sleep-peer.zip",
            source_label="private-sleep-peer-label",
            parser_version=ARCHIVE_FORMAT,
            is_synthetic=True,
        )
        db.add_all((source_raw, peer_raw))
        db.flush()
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
            raw_contribution_id=source_raw.id,
            input_lineage=[{"provenance": "mock", "raw_contribution_id": str(source_raw.id)}],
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
            raw_contribution_id=peer_raw.id,
            input_lineage=[{"provenance": "mock", "raw_contribution_id": str(peer_raw.id)}],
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
            canonical = next(
                row
                for row in csv.DictReader(inventory.splitlines())
                if row["input_kind"] == "sleep_session"
            )
            canonical_sources = json.loads(canonical["source_lineage_json"])
            contributor_sources = json.loads(contributor["source_lineage_json"])
            assert {source["content_digest"] for source in canonical_sources} == {
                source_raw.content_digest,
                peer_raw.content_digest,
            }
            assert [source["content_digest"] for source in contributor_sources] == [
                peer_raw.content_digest
            ]
            assert "private-sleep-source-label" not in inventory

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
