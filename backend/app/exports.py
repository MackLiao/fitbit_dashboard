"""Durable, study-scoped CSV ZIP exports from immutable Fieldwork revisions."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import secrets
import uuid
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import BinaryIO

from sqlalchemy import and_, insert, or_, select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import selectinload, sessionmaker

from app.access import AccessDenied
from app.models import (
    CurrentDailySummary,
    CurrentDatasetPartition,
    DailySummaryRevision,
    DatasetPartition,
    ExportAttempt,
    ExportInputRevision,
    ExportJob,
    ExportParticipant,
    ExportResolution,
    JobStatus,
    MetricName,
    ProvenanceKind,
    SleepSessionRevision,
    SleepStageRevision,
    Study,
    User,
)
from app.publication import (
    CanonicalSleepSelection,
    PublicationValidationError,
    resolve_source_lineage_metadata,
    select_current_sleep_sessions_range,
    sleep_minutes,
)
from app.research import (
    MAX_DAILY_RANGE_DAYS,
    ResearchLimitError,
    require_participants_authorized_in_study,
    require_research_study,
)
from app.storage import PrivateStorage, StoredArtifact

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_LEASE_SECONDS = 120
MAX_EXPORT_PARTICIPANTS = 100
MAX_DETAIL_EXPORT_DAYS = 366
MAX_DETAIL_PARTITIONS = 10_000
MAX_DETAIL_ROWS = 1_000_000
MAX_DETAIL_SLEEP_SESSIONS = 20_000
MAX_DETAIL_SLEEP_STAGES = 250_000
SNAPSHOT_BATCH_SIZE = 1_000
EXPORT_HEARTBEAT_ROW_INTERVAL = 1_000
CALCULATION_VERSION = "fieldwork-current-v2-utc-duration"


class ExportAuthorizationError(PermissionError):
    """The requester or every selected participant no longer has export access."""


class ExportValidationError(ValueError):
    """A requested export cannot be generated within the documented limits."""


class ExportClaimLostError(RuntimeError):
    """The export worker no longer owns the durable export lease."""


@dataclass(frozen=True)
class ClaimedExportJob:
    job_id: uuid.UUID
    claim_token: str
    attempt_number: int
    job: ExportJob


@dataclass(frozen=True)
class ExportWorkerResult:
    job_id: uuid.UUID
    status: JobStatus | None
    failure_code: str | None = None


@dataclass(frozen=True)
class ExportArtifactResult:
    stored: StoredArtifact
    file_rows: dict[str, int]


def create_export_job(
    db: OrmSession,
    requester: User,
    study_id: uuid.UUID,
    *,
    participant_ids: tuple[uuid.UUID, ...],
    start_date: date,
    end_date: date,
    measures: tuple[MetricName, ...],
    resolution: ExportResolution,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> ExportJob:
    """Authorize and persist a cohort request without pretending it has one owner."""

    _validate_export_request(
        participant_ids=participant_ids,
        start_date=start_date,
        end_date=end_date,
        measures=measures,
        resolution=resolution,
        max_attempts=max_attempts,
    )
    try:
        participants = require_participants_authorized_in_study(
            db, requester, study_id, participant_ids
        )
    except AccessDenied as error:
        raise ExportAuthorizationError(str(error)) from error
    job = ExportJob(
        study_id=study_id,
        requested_by_user_id=requester.id,
        requested_start_date=start_date,
        requested_end_date=end_date,
        measures=[metric.value for metric in measures],
        resolution=resolution,
        participant_count=len(participants),
        status=JobStatus.QUEUED,
        max_attempts=max_attempts,
    )
    db.add(job)
    db.flush()
    db.add_all(
        ExportParticipant(
            export_job_id=job.id,
            participant_id=participant.id,
            participant_code=participant.participant_code,
        )
        for participant in participants
    )
    db.flush()
    return job


def claim_next_export_job(
    db: OrmSession,
    *,
    now: datetime | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> ClaimedExportJob | None:
    """Claim one eligible export by stable ``(created_at, id)`` queue order.

    ``next_run_at`` and an expired lease only control eligibility. A retried job
    keeps its original queue position once its bounded backoff delay has elapsed.
    """

    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    claimed_at = _now(now)
    db.flush()
    while True:
        job = db.scalar(
            select(ExportJob)
            .execution_options(populate_existing=True)
            .where(
                or_(
                    and_(
                        ExportJob.status == JobStatus.QUEUED,
                        ExportJob.next_run_at <= claimed_at,
                    ),
                    and_(
                        ExportJob.status == JobStatus.RUNNING,
                        ExportJob.lease_expires_at <= claimed_at,
                    ),
                )
            )
            .order_by(ExportJob.created_at, ExportJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        if job.status == JobStatus.RUNNING and job.attempt_count >= job.max_attempts:
            _close_export_attempt(
                db, job, job.claim_token, "lease_expired", "lease_expired", claimed_at
            )
            job.status = JobStatus.FAILED
            job.claim_token = None
            job.lease_expires_at = None
            job.completed_at = claimed_at
            db.flush()
            continue
        if job.status == JobStatus.RUNNING:
            _close_export_attempt(
                db, job, job.claim_token, "lease_expired", "lease_expired", claimed_at
            )
        token = secrets.token_urlsafe(32)
        job.status = JobStatus.RUNNING
        job.attempt_count += 1
        job.claim_token = token
        job.claimed_at = claimed_at
        job.last_heartbeat_at = claimed_at
        job.lease_expires_at = claimed_at + timedelta(seconds=lease_seconds)
        job.failure_code = None
        job.failure_detail = None
        job.completed_at = None
        db.add(
            ExportAttempt(
                export_job_id=job.id,
                attempt_number=job.attempt_count,
                claim_token=token,
                started_at=claimed_at,
            )
        )
        db.flush()
        return ClaimedExportJob(
            job_id=job.id,
            claim_token=token,
            attempt_number=job.attempt_count,
            job=job,
        )


def verify_export_claim(
    db: OrmSession, claim: ClaimedExportJob, *, now: datetime | None = None
) -> ExportJob:
    checked_at = _now(now)
    db.flush()
    job = db.scalar(
        select(ExportJob)
        .execution_options(populate_existing=True)
        .where(ExportJob.id == claim.job_id)
        .with_for_update()
    )
    if (
        job is None
        or job.status != JobStatus.RUNNING
        or job.claim_token != claim.claim_token
        or job.lease_expires_at is None
        or job.lease_expires_at <= checked_at
    ):
        raise ExportClaimLostError("the worker no longer owns this export claim")
    return job


def heartbeat_export_claim(
    db: OrmSession,
    claim: ClaimedExportJob,
    *,
    now: datetime | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    checkpoint: dict[str, int] | None = None,
) -> None:
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    checked_at = _now(now)
    job = verify_export_claim(db, claim, now=checked_at)
    job.last_heartbeat_at = checked_at
    job.lease_expires_at = checked_at + timedelta(seconds=lease_seconds)
    if checkpoint is not None:
        _export_attempt_for_claim(db, job.id, claim.claim_token).checkpoint = dict(checkpoint)
    db.flush()


def complete_export_claim(
    db: OrmSession,
    claim: ClaimedExportJob,
    *,
    result_counts: dict[str, int],
    now: datetime | None = None,
) -> ExportJob:
    completed_at = _now(now)
    job = verify_export_claim(db, claim, now=completed_at)
    _close_export_attempt(db, job, claim.claim_token, "succeeded", None, completed_at)
    job.status = JobStatus.SUCCEEDED
    job.claim_token = None
    job.lease_expires_at = None
    job.completed_at = completed_at
    job.result_counts = dict(result_counts)
    db.flush()
    return job


def fail_export_claim(
    db: OrmSession,
    claim: ClaimedExportJob,
    *,
    code: str,
    transient: bool,
    detail: str | None = None,
    now: datetime | None = None,
) -> ExportJob:
    failed_at = _now(now)
    job = verify_export_claim(db, claim, now=failed_at)
    retry = transient and job.attempt_count < job.max_attempts
    _close_export_attempt(
        db,
        job,
        claim.claim_token,
        "retry_scheduled" if retry else "failed",
        code,
        failed_at,
    )
    job.claim_token = None
    job.lease_expires_at = None
    job.failure_code = code[:100]
    job.failure_detail = _safe_failure_detail(detail)
    if retry:
        job.status = JobStatus.QUEUED
        job.next_run_at = failed_at + timedelta(
            seconds=min(300, 5 * (2 ** max(0, job.attempt_count - 1)))
        )
    else:
        job.status = JobStatus.FAILED
        job.completed_at = failed_at
    db.flush()
    return job


def requeue_export_for_admin(
    db: OrmSession, job: ExportJob, *, now: datetime | None = None
) -> None:
    if job.status not in {JobStatus.FAILED, JobStatus.CANCELLED}:
        raise ValueError("only final exports can be retried")
    job.status = JobStatus.QUEUED
    job.max_attempts = job.attempt_count + DEFAULT_MAX_ATTEMPTS
    job.next_run_at = _now(now)
    job.completed_at = None
    job.failure_code = None
    job.failure_detail = None
    db.flush()


def process_claimed_export_job(
    session_factory: sessionmaker[OrmSession], storage: PrivateStorage, claim: ClaimedExportJob
) -> ExportWorkerResult:
    """Capture immutable references, stream an isolated ZIP, then fence publication.

    A failed or stale attempt can leave an unreachable private file behind, but it
    can never attach it to a job after a newer claim has completed.
    """

    try:
        _capture_export_snapshot(session_factory, claim)
        _heartbeat(session_factory, claim, {"snapshot": 1})
        artifact = _generate_export_artifact(session_factory, storage, claim)
        with session_factory() as db:
            try:
                job = verify_export_claim(db, claim)
                _authorize_export_job(db, job)
                job.artifact_relative_path = artifact.stored.relative_path
                job.artifact_digest = artifact.stored.content_digest
                job.artifact_size_bytes = artifact.stored.byte_size
                complete_export_claim(db, claim, result_counts=artifact.file_rows)
                db.commit()
                return ExportWorkerResult(job_id=claim.job_id, status=JobStatus.SUCCEEDED)
            except Exception:
                db.rollback()
                raise
    except ExportAuthorizationError:
        return _fail_after_error(session_factory, claim, "export_not_authorized", transient=False)
    except ExportValidationError as error:
        return _fail_after_error(
            session_factory,
            claim,
            "export_invalid",
            transient=False,
            detail=str(error),
        )
    except ExportClaimLostError:
        return ExportWorkerResult(job_id=claim.job_id, status=None, failure_code="claim_lost")
    except Exception:
        return _fail_after_error(session_factory, claim, "export_internal", transient=True)


def authorize_export_download(db: OrmSession, requester: User, export_id: uuid.UUID) -> ExportJob:
    """Require both requester ownership and currently valid full-cohort scope."""

    job = db.scalar(
        select(ExportJob)
        .where(ExportJob.id == export_id, ExportJob.requested_by_user_id == requester.id)
        .with_for_update()
    )
    if job is None:
        raise ExportAuthorizationError("The export is unavailable.")
    _authorize_export_job(db, job, requester=requester)
    if (
        job.status != JobStatus.SUCCEEDED
        or job.artifact_relative_path is None
        or job.artifact_digest is None
    ):
        raise ExportValidationError("The export artifact is not available.")
    return job


def list_requester_exports(db: OrmSession, requester: User, study_id: uuid.UUID) -> list[ExportJob]:
    try:
        require_research_study(db, requester, study_id)
    except AccessDenied as error:
        raise ExportAuthorizationError(str(error)) from error
    return list(
        db.scalars(
            select(ExportJob)
            .where(ExportJob.study_id == study_id, ExportJob.requested_by_user_id == requester.id)
            .order_by(ExportJob.created_at.desc(), ExportJob.id.desc())
        )
    )


def get_requester_export(db: OrmSession, requester: User, export_id: uuid.UUID) -> ExportJob:
    """Read a safe status receipt only from the requester's active study scope."""

    job = db.scalar(
        select(ExportJob).where(
            ExportJob.id == export_id, ExportJob.requested_by_user_id == requester.id
        )
    )
    if job is None:
        raise ExportAuthorizationError("The export is unavailable.")
    try:
        require_research_study(db, requester, job.study_id)
    except AccessDenied as error:
        raise ExportAuthorizationError(str(error)) from error
    return job


def _capture_export_snapshot(
    session_factory: sessionmaker[OrmSession], claim: ClaimedExportJob
) -> None:
    """Capture current pointer targets in one repeatable-read export transaction."""

    with session_factory() as db:
        try:
            # This is deliberately the first database interaction in this worker
            # transaction. Request auth has its own API-session transaction;
            # export snapshots begin cleanly at repeatable-read isolation.
            db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            job = verify_export_claim(db, claim)
            participants = _authorize_export_job(db, job)
            # `snapshot_at`, rather than the presence of inventory rows, is the
            # completion marker: an authorized empty selection is still an
            # immutable snapshot and must not acquire later imports on retry.
            if job.snapshot_at is None:
                counts, warnings = _persist_snapshot_inputs(db, job, participants)
                job.result_counts = counts
                job.warnings = warnings
                job.snapshot_at = datetime.now(UTC)
            db.commit()
        except Exception:
            db.rollback()
            raise


def _authorize_export_job(
    db: OrmSession, job: ExportJob, *, requester: User | None = None
) -> list[ExportParticipant]:
    principal = requester
    if principal is None:
        principal = db.scalar(
            select(User)
            .execution_options(populate_existing=True)
            .where(User.id == job.requested_by_user_id)
            .with_for_update()
        )
    if principal is None or not principal.is_active:
        raise ExportAuthorizationError("The export requester is no longer active.")
    participants = list(
        db.scalars(
            select(ExportParticipant)
            .execution_options(populate_existing=True)
            .where(ExportParticipant.export_job_id == job.id)
            .order_by(ExportParticipant.participant_code, ExportParticipant.id)
            .with_for_update()
        )
    )
    if len(participants) != job.participant_count:
        raise ExportAuthorizationError("The export cohort is incomplete.")
    try:
        require_participants_authorized_in_study(
            db, principal, job.study_id, tuple(item.participant_id for item in participants)
        )
    except (AccessDenied, ResearchLimitError) as error:
        raise ExportAuthorizationError(
            "Every selected participant must retain active sharing in the selected study."
        ) from error
    return participants


def _persist_snapshot_inputs(
    db: OrmSession, job: ExportJob, participants: Sequence[ExportParticipant]
) -> tuple[dict[str, int], list[str]]:
    participant_ids = tuple(item.participant_id for item in participants)
    measure_values = tuple(job.measures)
    daily_count = 0
    detail_partitions = 0
    detail_rows = 0
    sleep_sessions = 0
    sleep_stages = 0
    warnings: set[str] = set()

    daily_statement = (
        select(DailySummaryRevision)
        .join(
            CurrentDailySummary,
            CurrentDailySummary.summary_revision_id == DailySummaryRevision.id,
        )
        .where(
            CurrentDailySummary.participant_id.in_(participant_ids),
            CurrentDailySummary.local_date.between(
                job.requested_start_date, job.requested_end_date
            ),
            CurrentDailySummary.metric.in_(measure_values),
        )
        .order_by(
            CurrentDailySummary.participant_id,
            CurrentDailySummary.local_date,
            CurrentDailySummary.metric,
        )
        .execution_options(yield_per=SNAPSHOT_BATCH_SIZE)
    )
    summaries: list[DailySummaryRevision] = []
    for summary in db.scalars(daily_statement):
        daily_count += 1
        if summary.provenance.value == "demo_summary" and summary.raw_observation_count is None:
            warnings.add("daily-only history has no source-resolution rows")
        summaries.append(summary)
        if len(summaries) >= SNAPSHOT_BATCH_SIZE:
            db.execute(insert(ExportInputRevision), _daily_snapshot_rows(db, job.id, summaries))
            summaries.clear()
    if summaries:
        db.execute(insert(ExportInputRevision), _daily_snapshot_rows(db, job.id, summaries))

    if job.resolution == ExportResolution.DETAIL:
        partition_statement = (
            select(DatasetPartition)
            .join(
                CurrentDatasetPartition,
                CurrentDatasetPartition.partition_id == DatasetPartition.id,
            )
            .where(
                CurrentDatasetPartition.participant_id.in_(participant_ids),
                CurrentDatasetPartition.local_date.between(
                    job.requested_start_date, job.requested_end_date
                ),
                CurrentDatasetPartition.metric.in_(measure_values),
            )
            .order_by(
                CurrentDatasetPartition.participant_id,
                CurrentDatasetPartition.local_date,
                CurrentDatasetPartition.metric,
            )
            .execution_options(yield_per=SNAPSHOT_BATCH_SIZE)
        )
        partitions: list[DatasetPartition] = []
        for partition in db.scalars(partition_statement):
            detail_partitions += 1
            detail_rows += partition.row_count
            if detail_partitions > MAX_DETAIL_PARTITIONS or detail_rows > MAX_DETAIL_ROWS:
                raise ExportValidationError(
                    "The selected source-resolution export exceeds its limit."
                )
            partitions.append(partition)
            if len(partitions) >= SNAPSHOT_BATCH_SIZE:
                db.execute(
                    insert(ExportInputRevision),
                    _partition_snapshot_rows(db, job.id, partitions),
                )
                partitions.clear()
        if partitions:
            db.execute(
                insert(ExportInputRevision),
                _partition_snapshot_rows(db, job.id, partitions),
            )

        if MetricName.SLEEP.value in measure_values:
            sleep_entries: list[dict] = []
            for participant_id in participant_ids:
                try:
                    selections = select_current_sleep_sessions_range(
                        db,
                        participant_id,
                        job.requested_start_date,
                        job.requested_end_date,
                        limit=MAX_DETAIL_SLEEP_SESSIONS,
                        stage_limit=MAX_DETAIL_SLEEP_STAGES,
                    )
                except PublicationValidationError as error:
                    raise ExportValidationError(
                        "The selected sleep detail exceeds its session or stage limit."
                    ) from error
                revision_by_id = {
                    selection.session.id: selection.session for selection in selections
                }
                contributor_ids = tuple(
                    revision_id
                    for selection in selections
                    for revision_id in selection.contributing_revision_ids
                    if revision_id not in revision_by_id
                )
                if contributor_ids:
                    revision_by_id.update(
                        {
                            revision.id: revision
                            for revision in db.scalars(
                                select(SleepSessionRevision).where(
                                    SleepSessionRevision.id.in_(contributor_ids)
                                )
                            )
                        }
                    )
                for selection in selections:
                    sleep_sessions += 1
                    sleep_stage_count = len(selection.session.stages)
                    sleep_stages += sleep_stage_count
                    detail_rows += 1 + sleep_stage_count
                    if (
                        sleep_sessions > MAX_DETAIL_SLEEP_SESSIONS
                        or sleep_stages > MAX_DETAIL_SLEEP_STAGES
                        or detail_rows > MAX_DETAIL_ROWS
                    ):
                        raise ExportValidationError(
                            "The selected source-resolution export exceeds its limit."
                        )
                sleep_entries.extend(
                    _sleep_snapshot_rows(
                        db,
                        job.id,
                        participant_id,
                        selections,
                        revision_by_id,
                    )
                )
                while len(sleep_entries) >= SNAPSHOT_BATCH_SIZE:
                    db.execute(insert(ExportInputRevision), sleep_entries[:SNAPSHOT_BATCH_SIZE])
                    del sleep_entries[:SNAPSHOT_BATCH_SIZE]
            if sleep_entries:
                db.execute(insert(ExportInputRevision), sleep_entries)
        if detail_partitions == 0 and sleep_sessions == 0:
            warnings.add("no stored source-resolution records fall in the selected dates")
    if daily_count == 0:
        warnings.add("no current daily summaries fall in the selected dates")
    return (
        {
            "daily_rows": daily_count,
            "detail_partitions": detail_partitions,
            "detail_rows": detail_rows,
            "sleep_sessions": sleep_sessions,
            "sleep_stages": sleep_stages,
        },
        sorted(warnings),
    )


def _daily_snapshot_rows(
    db: OrmSession,
    export_job_id: uuid.UUID,
    summaries: Sequence[DailySummaryRevision],
) -> list[dict]:
    metadata = _resolve_snapshot_lineage_metadata(
        db,
        [(summary.input_lineage, None, summary.provenance) for summary in summaries],
    )
    return [
        {
            "export_job_id": export_job_id,
            "participant_id": summary.participant_id,
            "input_kind": "daily_summary",
            "metric": summary.metric.value,
            "local_date": summary.local_date,
            "immutable_id": summary.id,
            "input_digest": _daily_summary_digest(summary),
            "input_provenance": summary.provenance.value,
            "synthetic_status": lineage.synthetic_status,
            "source_lineage": list(lineage.entries),
            "row_count": summary.raw_observation_count or 0,
        }
        for summary, lineage in zip(summaries, metadata, strict=True)
    ]


def _partition_snapshot_rows(
    db: OrmSession,
    export_job_id: uuid.UUID,
    partitions: Sequence[DatasetPartition],
) -> list[dict]:
    metadata = _resolve_snapshot_lineage_metadata(
        db,
        [
            (partition.input_lineage, partition.raw_contribution_id, partition.provenance)
            for partition in partitions
        ],
    )
    return [
        {
            "export_job_id": export_job_id,
            "participant_id": partition.participant_id,
            "input_kind": "dataset_partition",
            "metric": partition.metric.value,
            "local_date": partition.local_date,
            "immutable_id": partition.id,
            "input_digest": partition.content_digest,
            "input_provenance": partition.provenance.value,
            "synthetic_status": lineage.synthetic_status,
            "source_lineage": list(lineage.entries),
            "row_count": partition.row_count,
        }
        for partition, lineage in zip(partitions, metadata, strict=True)
    ]


def _sleep_snapshot_rows(
    db: OrmSession,
    export_job_id: uuid.UUID,
    participant_id: uuid.UUID,
    selections: Sequence[CanonicalSleepSelection],
    revision_by_id: dict[uuid.UUID, SleepSessionRevision],
) -> list[dict]:
    rows: list[dict[str, object]] = []
    inputs: list[tuple[object, uuid.UUID | None, ProvenanceKind | str]] = []
    for selection in selections:
        session = selection.session
        rows.append(
            {
                "export_job_id": export_job_id,
                "participant_id": participant_id,
                "input_kind": "sleep_session",
                "metric": MetricName.SLEEP.value,
                "local_date": session.end_local_date,
                "immutable_id": session.id,
                "input_digest": session.semantic_digest,
                "input_provenance": session.provenance.value,
                "row_count": len(session.stages),
            }
        )
        # The canonical row must retain all exact-peer contributing source
        # references, not just the one immutable revision selected for display.
        inputs.append((selection.input_lineage, session.raw_contribution_id, session.provenance))
        for revision_id in selection.contributing_revision_ids:
            revision = revision_by_id[revision_id]
            rows.append(
                {
                    "export_job_id": export_job_id,
                    "participant_id": participant_id,
                    "input_kind": "sleep_contributing_revision",
                    "metric": MetricName.SLEEP.value,
                    "local_date": session.end_local_date,
                    "immutable_id": revision.id,
                    "input_digest": revision.semantic_digest,
                    "input_provenance": revision.provenance.value,
                    "row_count": 0,
                }
            )
            inputs.append(
                (revision.input_lineage, revision.raw_contribution_id, revision.provenance)
            )
    metadata = _resolve_snapshot_lineage_metadata(db, inputs)
    for row, lineage in zip(rows, metadata, strict=True):
        row["synthetic_status"] = lineage.synthetic_status
        row["source_lineage"] = list(lineage.entries)
    return rows


def _resolve_snapshot_lineage_metadata(
    db: OrmSession,
    inputs: Sequence[tuple[object, uuid.UUID | None, ProvenanceKind | str]],
):
    try:
        return resolve_source_lineage_metadata(db, inputs)
    except PublicationValidationError as error:
        raise ExportValidationError(
            "The selected export has an invalid immutable input lineage."
        ) from error


def _generate_export_artifact(
    session_factory: sessionmaker[OrmSession],
    storage: PrivateStorage,
    claim: ClaimedExportJob,
) -> ExportArtifactResult:
    file_rows: dict[str, int] = {}
    generated_rows = 0
    export_id = claim.job_id

    def report_progress(rows_written: int) -> None:
        nonlocal generated_rows
        generated_rows += rows_written
        _heartbeat(
            session_factory,
            claim,
            {"snapshot": 1, "generated_rows": generated_rows},
        )

    def write_archive(handle: BinaryIO) -> None:
        with session_factory() as db:
            job, study = db.execute(
                select(ExportJob, Study)
                .join(Study, Study.id == ExportJob.study_id)
                .where(ExportJob.id == export_id)
            ).one()
            participants = list(
                db.scalars(
                    select(ExportParticipant)
                    .where(ExportParticipant.export_job_id == job.id)
                    .order_by(ExportParticipant.participant_code, ExportParticipant.id)
                )
            )
            with zipfile.ZipFile(
                handle,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=6,
                strict_timestamps=True,
            ) as archive:
                files: dict[str, dict[str, int | str]] = {}
                files["daily.csv"] = _write_csv_member(
                    archive,
                    "daily.csv",
                    (
                        "participant_code",
                        "local_date",
                        "metric",
                        "value_integer",
                        "value_decimal",
                        "observed_count",
                        "raw_observation_count",
                        "provenance",
                        "synthetic_status",
                        "summary_revision_id",
                    ),
                    _daily_csv_rows(db, job.id),
                    progress=report_progress,
                )
                if job.resolution == ExportResolution.DETAIL:
                    if MetricName.STEPS.value in job.measures:
                        files["steps.csv"] = _write_csv_member(
                            archive,
                            "steps.csv",
                            (
                                "participant_code",
                                "local_date",
                                "start_time_utc",
                                "end_time_utc",
                                "start_offset_seconds",
                                "end_offset_seconds",
                                "count",
                                "provenance",
                                "synthetic_status",
                                "partition_revision_id",
                            ),
                            _step_csv_rows(db, storage, job.id),
                            progress=report_progress,
                        )
                    if MetricName.HEART_RATE.value in job.measures:
                        files["heart-rate.csv"] = _write_csv_member(
                            archive,
                            "heart-rate.csv",
                            (
                                "participant_code",
                                "local_date",
                                "sample_time_utc",
                                "offset_seconds",
                                "beats_per_minute",
                                "provenance",
                                "synthetic_status",
                                "partition_revision_id",
                            ),
                            _heart_rate_csv_rows(db, storage, job.id),
                            progress=report_progress,
                        )
                    if MetricName.SLEEP.value in job.measures:
                        files["sleep-sessions.csv"] = _write_csv_member(
                            archive,
                            "sleep-sessions.csv",
                            (
                                "participant_code",
                                "end_local_date",
                                "start_time_utc",
                                "end_time_utc",
                                "start_offset_seconds",
                                "end_offset_seconds",
                                "sleep_type",
                                "processed",
                                "stages_status",
                                "asleep_minutes",
                                "provenance",
                                "synthetic_status",
                                "session_revision_id",
                            ),
                            _sleep_session_csv_rows(db, job.id),
                            progress=report_progress,
                        )
                        files["sleep-stages.csv"] = _write_csv_member(
                            archive,
                            "sleep-stages.csv",
                            (
                                "session_revision_id",
                                "position",
                                "start_time_utc",
                                "end_time_utc",
                                "start_offset_seconds",
                                "end_offset_seconds",
                                "stage_type",
                                "provenance",
                                "synthetic_status",
                            ),
                            _sleep_stage_csv_rows(db, job.id),
                            progress=report_progress,
                        )
                files["input-inventory.csv"] = _write_csv_member(
                    archive,
                    "input-inventory.csv",
                    (
                        "participant_code",
                        "input_kind",
                        "metric",
                        "local_date",
                        "immutable_revision_id",
                        "input_digest",
                        "input_provenance",
                        "synthetic_status",
                        "source_lineage_json",
                        "row_count",
                    ),
                    _inventory_csv_rows(db, job.id),
                    progress=report_progress,
                )
                manifest = _manifest(
                    job,
                    study,
                    participants,
                    files,
                    _input_provenance_metadata(db, job.id),
                )
                archive.writestr(
                    "manifest.json",
                    json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8"),
                )
                file_rows.update(
                    {name: int(metadata["row_count"]) for name, metadata in files.items()}
                )

    stored = storage.write_export_stream(write_archive)
    return ExportArtifactResult(stored=stored, file_rows=file_rows)


def _daily_csv_rows(db: OrmSession, export_id: uuid.UUID) -> Iterable[tuple[object, ...]]:
    statement = (
        select(
            ExportParticipant.participant_code,
            DailySummaryRevision,
            ExportInputRevision.synthetic_status,
        )
        .join(
            ExportInputRevision,
            (ExportInputRevision.participant_id == ExportParticipant.participant_id)
            & (ExportInputRevision.export_job_id == ExportParticipant.export_job_id),
        )
        .join(DailySummaryRevision, DailySummaryRevision.id == ExportInputRevision.immutable_id)
        .where(
            ExportInputRevision.export_job_id == export_id,
            ExportInputRevision.input_kind == "daily_summary",
        )
        .order_by(
            ExportParticipant.participant_code,
            DailySummaryRevision.local_date,
            DailySummaryRevision.metric,
        )
        .execution_options(yield_per=SNAPSHOT_BATCH_SIZE)
    )
    for participant_code, summary, synthetic_status in db.execute(statement):
        yield (
            participant_code,
            summary.local_date,
            summary.metric.value,
            summary.value_integer,
            summary.value_decimal,
            summary.observed_count,
            summary.raw_observation_count,
            summary.provenance.value,
            synthetic_status,
            summary.id,
        )


def _partition_rows(
    db: OrmSession, export_id: uuid.UUID, metric: str
) -> Iterable[tuple[str, DatasetPartition, ExportInputRevision]]:
    statement = (
        select(ExportParticipant.participant_code, DatasetPartition, ExportInputRevision)
        .join(
            ExportInputRevision,
            (ExportInputRevision.participant_id == ExportParticipant.participant_id)
            & (ExportInputRevision.export_job_id == ExportParticipant.export_job_id),
        )
        .join(DatasetPartition, DatasetPartition.id == ExportInputRevision.immutable_id)
        .where(
            ExportInputRevision.export_job_id == export_id,
            ExportInputRevision.input_kind == "dataset_partition",
            ExportInputRevision.metric == metric,
        )
        .order_by(
            ExportParticipant.participant_code,
            DatasetPartition.local_date,
            DatasetPartition.id,
        )
        .execution_options(yield_per=500)
    )
    yield from db.execute(statement)


def _step_csv_rows(
    db: OrmSession, storage: PrivateStorage, export_id: uuid.UUID
) -> Iterable[tuple[object, ...]]:
    for participant_code, partition, input_revision in _partition_rows(
        db, export_id, MetricName.STEPS.value
    ):
        for row in storage.read_steps(partition.relative_path):
            yield (
                participant_code,
                row.local_date,
                row.start_time_utc,
                row.end_time_utc,
                row.start_offset_seconds,
                row.end_offset_seconds,
                row.count,
                input_revision.input_provenance,
                input_revision.synthetic_status,
                partition.id,
            )


def _heart_rate_csv_rows(
    db: OrmSession, storage: PrivateStorage, export_id: uuid.UUID
) -> Iterable[tuple[object, ...]]:
    for participant_code, partition, input_revision in _partition_rows(
        db, export_id, MetricName.HEART_RATE.value
    ):
        for row in storage.read_heart_rate(partition.relative_path):
            yield (
                participant_code,
                row.local_date,
                row.sample_time_utc,
                row.offset_seconds,
                row.beats_per_minute,
                input_revision.input_provenance,
                input_revision.synthetic_status,
                partition.id,
            )


def _sleep_session_csv_rows(db: OrmSession, export_id: uuid.UUID) -> Iterable[tuple[object, ...]]:
    statement = (
        select(
            ExportParticipant.participant_code,
            SleepSessionRevision,
            ExportInputRevision.synthetic_status,
        )
        .join(
            ExportInputRevision,
            (ExportInputRevision.participant_id == ExportParticipant.participant_id)
            & (ExportInputRevision.export_job_id == ExportParticipant.export_job_id),
        )
        .join(SleepSessionRevision, SleepSessionRevision.id == ExportInputRevision.immutable_id)
        .where(
            ExportInputRevision.export_job_id == export_id,
            ExportInputRevision.input_kind == "sleep_session",
        )
        .options(selectinload(SleepSessionRevision.stages))
        .order_by(
            ExportParticipant.participant_code,
            SleepSessionRevision.end_local_date,
            SleepSessionRevision.start_time_utc,
            SleepSessionRevision.id,
        )
        .execution_options(yield_per=SNAPSHOT_BATCH_SIZE)
    )
    for participant_code, session, synthetic_status in db.execute(statement):
        asleep = sleep_minutes(session)
        yield (
            participant_code,
            session.end_local_date,
            session.start_time_utc,
            session.end_time_utc,
            session.start_offset_seconds,
            session.end_offset_seconds,
            session.sleep_type.value,
            session.processed,
            session.stages_status.value,
            asleep,
            session.provenance.value,
            synthetic_status,
            session.id,
        )


def _sleep_stage_csv_rows(db: OrmSession, export_id: uuid.UUID) -> Iterable[tuple[object, ...]]:
    statement = (
        select(
            SleepStageRevision,
            ExportInputRevision.input_provenance,
            ExportInputRevision.synthetic_status,
        )
        .join(
            SleepSessionRevision,
            SleepSessionRevision.id == SleepStageRevision.session_revision_id,
        )
        .join(
            ExportInputRevision,
            ExportInputRevision.immutable_id == SleepSessionRevision.id,
        )
        .where(
            ExportInputRevision.export_job_id == export_id,
            ExportInputRevision.input_kind == "sleep_session",
        )
        .order_by(SleepSessionRevision.id, SleepStageRevision.position)
    )
    for stage, provenance, synthetic_status in db.execute(statement):
        yield (
            stage.session_revision_id,
            stage.position,
            stage.start_time_utc,
            stage.end_time_utc,
            stage.start_offset_seconds,
            stage.end_offset_seconds,
            stage.stage_type,
            provenance,
            synthetic_status,
        )


def _inventory_csv_rows(db: OrmSession, export_id: uuid.UUID) -> Iterable[tuple[object, ...]]:
    statement = (
        select(ExportParticipant.participant_code, ExportInputRevision)
        .join(
            ExportInputRevision,
            (ExportInputRevision.participant_id == ExportParticipant.participant_id)
            & (ExportInputRevision.export_job_id == ExportParticipant.export_job_id),
        )
        .where(ExportInputRevision.export_job_id == export_id)
        .order_by(
            ExportParticipant.participant_code,
            ExportInputRevision.input_kind,
            ExportInputRevision.local_date,
            ExportInputRevision.immutable_id,
        )
        .execution_options(yield_per=SNAPSHOT_BATCH_SIZE)
    )
    for participant_code, item in db.execute(statement):
        yield (
            participant_code,
            item.input_kind,
            item.metric,
            item.local_date,
            item.immutable_id,
            item.input_digest,
            item.input_provenance,
            item.synthetic_status,
            json.dumps(item.source_lineage, sort_keys=True, separators=(",", ":")),
            item.row_count,
        )


class _DigestWriter(io.RawIOBase):
    def __init__(self, raw: BinaryIO) -> None:
        self.raw = raw
        self.digest = hashlib.sha256()

    def writable(self) -> bool:
        return True

    def write(self, value: bytes) -> int:
        self.digest.update(value)
        return self.raw.write(value)


def _write_csv_member(
    archive: zipfile.ZipFile,
    filename: str,
    header: tuple[str, ...],
    rows: Iterable[tuple[object, ...]],
    *,
    progress: Callable[[int], None] | None = None,
) -> dict[str, int | str]:
    count = 0
    pending_progress = 0
    with archive.open(filename, "w") as raw:
        sink = _DigestWriter(raw)
        text = io.TextIOWrapper(sink, encoding="utf-8", newline="", write_through=True)
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(tuple(_safe_csv_value(value) for value in header))
        for row in rows:
            writer.writerow(tuple(_safe_csv_value(value) for value in row))
            count += 1
            pending_progress += 1
            if progress is not None and pending_progress >= EXPORT_HEARTBEAT_ROW_INTERVAL:
                progress(pending_progress)
                pending_progress = 0
        text.flush()
        text.detach()
    if progress is not None:
        progress(pending_progress)
    return {"sha256": sink.digest.hexdigest(), "row_count": count}


def _safe_csv_value(value: object) -> object:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, str):
        return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
    return value


def _manifest(
    job: ExportJob,
    study: Study,
    participants: Sequence[ExportParticipant],
    files: dict[str, dict[str, int | str]],
    provenance: dict[str, list[str]],
) -> dict:
    return {
        "schema_version": "fieldwork-export/v1",
        "calculation_version": CALCULATION_VERSION,
        "calculation_notes": {
            "sleep_duration": (
                "staged sleep elapsed durations are calculated from UTC-normalized instants"
            ),
        },
        "export_id": str(job.id),
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "study_code": study.code,
        "participant_codes": [participant.participant_code for participant in participants],
        "requested_inclusive_local_dates": {
            "start_date": job.requested_start_date.isoformat(),
            "end_date": job.requested_end_date.isoformat(),
        },
        "measures": list(job.measures),
        "resolution": job.resolution.value,
        "units": {
            "steps": "steps",
            "heart_rate": "beats per minute",
            "sleep": "minutes asleep",
        },
        "aggregation": {
            "steps": "daily sum of canonical intervals",
            "heart_rate": "daily arithmetic mean of observed samples; not resting heart rate",
            "sleep": "decimal minutes asleep with separate session count",
            "demo_summary": (
                "daily-only demo_summary values are independently persisted synthetic summaries, "
                "not calculations from stored source-resolution rows"
            ),
            "comparison_weighting": "not included in this export",
        },
        "time_conventions": {
            "dates": "inclusive participant local calendar dates",
            "steps": "assigned by local start date",
            "heart_rate": "assigned by local sample date",
            "sleep": "assigned by local end date; selected stages may begin on a preceding date",
            "detail": "UTC instants retain original supplied offsets",
        },
        "missing_conventions": {
            "missing": "absent or null; no gap interpolation",
            "zero": "recorded zero remains an observed value",
            "coverage": "available records, not wear time or adherence",
            "pending_sleep": "unknown duration differs from no sleep record",
        },
        "provenance": {
            "input_provenance_categories": provenance["categories"],
            "derived_input_provenance_categories": provenance["derived_categories"],
            "synthetic_statuses": provenance["synthetic_statuses"],
            "synthetic_daily_summary": (
                "demo_summary is explicitly labeled and has no fabricated detail"
            ),
            "source_types": "provider types and opaque immutable revisions only",
            "source_lineage": {
                "inventory_column": "source_lineage_json",
                "contents": (
                    "opaque raw contribution IDs, source content digests, provenance, and "
                    "synthetic classification for each immutable input revision"
                ),
            },
        },
        "input_inventory": files["input-inventory.csv"],
        "files": files,
        "warnings": list(job.warnings),
    }


def _input_provenance_metadata(db: OrmSession, export_id: uuid.UUID) -> dict[str, list[str]]:
    """Return actual frozen source categories without re-reading private source records."""

    rows = db.scalars(
        select(ExportInputRevision)
        .where(ExportInputRevision.export_job_id == export_id)
        .execution_options(yield_per=SNAPSHOT_BATCH_SIZE)
    )
    categories: set[str] = set()
    derived_categories: set[str] = set()
    statuses: set[str] = set()
    for item in rows:
        derived_categories.add(item.input_provenance)
        statuses.add(item.synthetic_status)
        for source in item.source_lineage:
            provenance = source.get("provenance")
            if isinstance(provenance, str):
                categories.add(provenance)
    # An already-frozen pre-0008 inventory intentionally has no backfilled
    # source rows. Preserve its original derived categories rather than change
    # that immutable snapshot during a later retry.
    if not categories:
        categories.update(derived_categories)
    return {
        "categories": sorted(categories),
        "derived_categories": sorted(derived_categories),
        "synthetic_statuses": sorted(statuses),
    }


def _daily_summary_digest(summary: DailySummaryRevision) -> str:
    return _digest_json(
        {
            "id": str(summary.id),
            "metric": summary.metric.value,
            "local_date": summary.local_date.isoformat(),
            "revision": summary.revision,
            "value_integer": summary.value_integer,
            "value_decimal": (
                str(summary.value_decimal) if summary.value_decimal is not None else None
            ),
            "observed_count": summary.observed_count,
            "raw_observation_count": summary.raw_observation_count,
            "conflict_count": summary.conflict_count,
            "provenance": summary.provenance.value,
            "input_lineage": summary.input_lineage,
        }
    )


def _digest_json(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def _validate_export_request(
    *,
    participant_ids: tuple[uuid.UUID, ...],
    start_date: date,
    end_date: date,
    measures: tuple[MetricName, ...],
    resolution: ExportResolution,
    max_attempts: int,
) -> None:
    if not participant_ids:
        raise ExportValidationError("At least one participant must be selected.")
    if len(participant_ids) > MAX_EXPORT_PARTICIPANTS:
        raise ExportValidationError("The participant selection exceeds the export limit.")
    if len(set(participant_ids)) != len(participant_ids):
        raise ExportValidationError("Participants must be selected only once.")
    if not measures or len(set(measures)) != len(measures):
        raise ExportValidationError("At least one distinct measure must be selected.")
    if end_date < start_date:
        raise ExportValidationError("end_date must be on or after start_date.")
    if resolution == ExportResolution.DAILY:
        maximum_days = MAX_DAILY_RANGE_DAYS
    else:
        maximum_days = MAX_DETAIL_EXPORT_DAYS
    if (end_date - start_date).days + 1 > maximum_days:
        raise ExportValidationError("The selected export date range exceeds its limit.")
    if max_attempts < 1:
        raise ExportValidationError("max_attempts must be positive.")


def _heartbeat(
    session_factory: sessionmaker[OrmSession], claim: ClaimedExportJob, checkpoint: dict[str, int]
) -> None:
    with session_factory() as db:
        try:
            heartbeat_export_claim(db, claim, checkpoint=checkpoint)
            db.commit()
        except Exception:
            db.rollback()
            raise


def _fail_after_error(
    session_factory: sessionmaker[OrmSession],
    claim: ClaimedExportJob,
    code: str,
    *,
    transient: bool,
    detail: str | None = None,
) -> ExportWorkerResult:
    with session_factory() as db:
        try:
            job = fail_export_claim(db, claim, code=code, transient=transient, detail=detail)
            db.commit()
            return ExportWorkerResult(job_id=claim.job_id, status=job.status, failure_code=code)
        except ExportClaimLostError:
            db.rollback()
            return ExportWorkerResult(job_id=claim.job_id, status=None, failure_code="claim_lost")
        except Exception:
            db.rollback()
            raise


def _export_attempt_for_claim(db: OrmSession, job_id: uuid.UUID, claim_token: str) -> ExportAttempt:
    attempt = db.scalar(
        select(ExportAttempt)
        .execution_options(populate_existing=True)
        .where(ExportAttempt.export_job_id == job_id, ExportAttempt.claim_token == claim_token)
        .with_for_update()
    )
    if attempt is None:
        raise ExportClaimLostError("the worker claim has no matching export attempt")
    return attempt


def _close_export_attempt(
    db: OrmSession,
    job: ExportJob,
    claim_token: str | None,
    outcome: str,
    failure_code: str | None,
    ended_at: datetime,
) -> None:
    if not claim_token:
        return
    attempt = _export_attempt_for_claim(db, job.id, claim_token)
    if attempt.ended_at is None:
        attempt.ended_at = ended_at
        attempt.outcome = outcome
        attempt.failure_code = failure_code


def _safe_failure_detail(detail: str | None) -> str | None:
    return " ".join((detail or "").split())[:500] or None


def _now(value: datetime | None = None) -> datetime:
    return value or datetime.now(UTC)
