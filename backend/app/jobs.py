"""Durable ingestion-job queue operations with database leases and claim ownership."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session as OrmSession

from app.models import IngestionJob, JobAttempt, JobKind, JobStatus, RawContribution

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_LEASE_SECONDS = 120


class ClaimLostError(RuntimeError):
    """Raised when a worker no longer owns a job lease."""


@dataclass(frozen=True)
class ClaimedJob:
    job_id: uuid.UUID
    claim_token: str
    attempt_number: int
    job: IngestionJob


def _now(value: datetime | None = None) -> datetime:
    return value or datetime.now(UTC)


def create_import_job(
    db: OrmSession,
    participant_id: uuid.UUID,
    raw_contribution: RawContribution,
    *,
    requested_by_user_id: uuid.UUID | None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> IngestionJob:
    """Create the one durable job that owns a raw archive contribution."""

    if raw_contribution.participant_id != participant_id:
        raise ValueError("raw contribution does not belong to the named participant")
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    job = IngestionJob(
        participant_id=participant_id,
        raw_contribution_id=raw_contribution.id,
        kind=JobKind.IMPORT_ARCHIVE,
        status=JobStatus.QUEUED,
        max_attempts=max_attempts,
        requested_by_user_id=requested_by_user_id,
    )
    db.add(job)
    db.flush()
    return job


def create_source_sync_job(
    db: OrmSession,
    participant_id: uuid.UUID,
    source_connection_id: uuid.UUID,
    *,
    requested_by_user_id: uuid.UUID | None = None,
) -> IngestionJob:
    job = IngestionJob(
        participant_id=participant_id,
        source_connection_id=source_connection_id,
        kind=JobKind.SYNC_SOURCE,
        status=JobStatus.QUEUED,
        requested_by_user_id=requested_by_user_id,
    )
    db.add(job)
    db.flush()
    return job


def claim_next_job(
    db: OrmSession, *, now: datetime | None = None, lease_seconds: int = DEFAULT_LEASE_SECONDS
) -> ClaimedJob | None:
    """Claim one eligible job by stable ``(created_at, id)`` queue order.

    ``next_run_at`` and an expired lease only control eligibility. A retried job
    keeps its original queue position once its bounded backoff delay has elapsed.
    """

    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    db.flush()
    claimed_at = _now(now)
    while True:
        statement = (
            select(IngestionJob)
            .execution_options(populate_existing=True)
            .where(
                or_(
                    and_(
                        IngestionJob.status == JobStatus.QUEUED,
                        IngestionJob.next_run_at <= claimed_at,
                    ),
                    and_(
                        IngestionJob.status == JobStatus.RUNNING,
                        IngestionJob.lease_expires_at <= claimed_at,
                    ),
                )
            )
            .order_by(IngestionJob.created_at, IngestionJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        job = db.scalar(statement)
        if job is None:
            return None
        if job.status == JobStatus.RUNNING and job.attempt_count >= job.max_attempts:
            _close_attempt(db, job, job.claim_token, "lease_expired", "lease_expired", claimed_at)
            job.status = JobStatus.FAILED
            job.claim_token = None
            job.lease_expires_at = None
            job.completed_at = claimed_at
            # Session factories deliberately disable autoflush.  Persist this
            # terminal transition before the loop's populate_existing query so
            # an expired final attempt cannot be selected indefinitely.
            db.flush()
            continue
        if job.status == JobStatus.RUNNING:
            _close_attempt(db, job, job.claim_token, "lease_expired", "lease_expired", claimed_at)
        return _start_claim(db, job, claimed_at, lease_seconds)


def claim_job_by_id(
    db: OrmSession,
    job_id: uuid.UUID,
    *,
    now: datetime | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> ClaimedJob | None:
    """Claim one known queued job without consuming another queue item's lease.

    Explicit demo seeding uses this narrow primitive to publish its own bounded
    synthetic windows through the same durable ingestion path while leaving any
    unrelated imported work for the ordinary worker.
    """

    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    db.flush()
    claimed_at = _now(now)
    job = db.scalar(
        select(IngestionJob)
        .execution_options(populate_existing=True)
        .where(
            IngestionJob.id == job_id,
            IngestionJob.status == JobStatus.QUEUED,
            IngestionJob.next_run_at <= claimed_at,
        )
        .with_for_update()
    )
    if job is None:
        return None
    return _start_claim(db, job, claimed_at, lease_seconds)


def _start_claim(
    db: OrmSession,
    job: IngestionJob,
    claimed_at: datetime,
    lease_seconds: int,
) -> ClaimedJob:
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
        JobAttempt(
            job_id=job.id,
            attempt_number=job.attempt_count,
            claim_token=token,
            started_at=claimed_at,
        )
    )
    db.flush()
    return ClaimedJob(
        job_id=job.id,
        claim_token=token,
        attempt_number=job.attempt_count,
        job=job,
    )


def verify_claim(db: OrmSession, claim: ClaimedJob, *, now: datetime | None = None) -> IngestionJob:
    """Lock and verify the live claim before heartbeat, publication, or completion."""

    checked_at = _now(now)
    db.flush()
    job = db.scalar(
        select(IngestionJob)
        .execution_options(populate_existing=True)
        .where(IngestionJob.id == claim.job_id)
        .with_for_update()
    )
    if (
        job is None
        or job.status != JobStatus.RUNNING
        or job.claim_token != claim.claim_token
        or job.lease_expires_at is None
        or job.lease_expires_at <= checked_at
    ):
        raise ClaimLostError("the worker no longer owns this job claim")
    return job


def heartbeat_claim(
    db: OrmSession,
    claim: ClaimedJob,
    *,
    now: datetime | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    checkpoint: dict[str, int] | None = None,
) -> None:
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    checked_at = _now(now)
    job = verify_claim(db, claim, now=checked_at)
    job.last_heartbeat_at = checked_at
    job.lease_expires_at = checked_at + timedelta(seconds=lease_seconds)
    if checkpoint is not None:
        attempt = _attempt_for_claim(db, job.id, claim.claim_token)
        attempt.checkpoint = dict(checkpoint)
    db.flush()


def complete_claim(
    db: OrmSession,
    claim: ClaimedJob,
    *,
    now: datetime | None = None,
    result_counts: dict[str, int] | None = None,
) -> IngestionJob:
    completed_at = _now(now)
    job = verify_claim(db, claim, now=completed_at)
    _close_attempt(db, job, claim.claim_token, "succeeded", None, completed_at)
    job.status = JobStatus.SUCCEEDED
    job.claim_token = None
    job.lease_expires_at = None
    job.completed_at = completed_at
    job.result_counts = dict(result_counts or {})
    db.flush()
    return job


def fail_claim(
    db: OrmSession,
    claim: ClaimedJob,
    *,
    code: str,
    transient: bool,
    detail: str | None = None,
    now: datetime | None = None,
) -> IngestionJob:
    """End a claim and schedule bounded retries only for controlled transient failures."""

    failed_at = _now(now)
    job = verify_claim(db, claim, now=failed_at)
    safe_detail = (detail or "")[:500] or None
    can_retry = transient and job.attempt_count < job.max_attempts
    outcome = "retry_scheduled" if can_retry else "failed"
    _close_attempt(db, job, claim.claim_token, outcome, code, failed_at)
    job.claim_token = None
    job.lease_expires_at = None
    job.failure_code = code[:100]
    job.failure_detail = safe_detail
    if can_retry:
        delay_seconds = min(300, 5 * (2 ** max(0, job.attempt_count - 1)))
        job.status = JobStatus.QUEUED
        job.next_run_at = failed_at + timedelta(seconds=delay_seconds)
    else:
        job.status = JobStatus.FAILED
        job.completed_at = failed_at
    db.flush()
    return job


def cancel_claim(
    db: OrmSession,
    claim: ClaimedJob,
    *,
    code: str,
    now: datetime | None = None,
) -> IngestionJob:
    cancelled_at = _now(now)
    job = verify_claim(db, claim, now=cancelled_at)
    _close_attempt(db, job, claim.claim_token, "cancelled", code, cancelled_at)
    job.status = JobStatus.CANCELLED
    job.claim_token = None
    job.lease_expires_at = None
    job.failure_code = code[:100]
    job.completed_at = cancelled_at
    db.flush()
    return job


def cancel_source_jobs(
    db: OrmSession,
    source_connection_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> list[IngestionJob]:
    """Cancel queued/running jobs for a disconnected source and close live attempts.

    Callers intentionally acquire these job locks before locking the source row:
    workers acquire a claimed job before they verify its source connection, which
    keeps disconnect and publication from forming an inverse lock cycle.
    """

    cancelled_at = _now(now)
    jobs = list(
        db.scalars(
            select(IngestionJob)
            .execution_options(populate_existing=True)
            .where(
                IngestionJob.source_connection_id == source_connection_id,
                IngestionJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            )
            .order_by(IngestionJob.created_at, IngestionJob.id)
            .with_for_update()
        )
    )
    for job in jobs:
        if job.status == JobStatus.RUNNING:
            _close_attempt(
                db,
                job,
                job.claim_token,
                "cancelled",
                "source_disconnected",
                cancelled_at,
            )
        job.status = JobStatus.CANCELLED
        job.claim_token = None
        job.lease_expires_at = None
        job.completed_at = cancelled_at
        job.failure_code = "source_disconnected"
        job.failure_detail = "The source was disconnected before collection completed."
    db.flush()
    return jobs


def requeue_job_for_admin(
    db: OrmSession, job: IngestionJob, *, now: datetime | None = None
) -> None:
    """Start another bounded retry cycle while retaining immutable attempt history."""

    if job.status not in {JobStatus.FAILED, JobStatus.CANCELLED}:
        raise ValueError("only final jobs can be retried")
    job.status = JobStatus.QUEUED
    job.max_attempts = job.attempt_count + DEFAULT_MAX_ATTEMPTS
    job.next_run_at = _now(now)
    job.completed_at = None
    job.failure_code = None
    job.failure_detail = None
    db.flush()


def _attempt_for_claim(db: OrmSession, job_id: uuid.UUID, claim_token: str) -> JobAttempt:
    attempt = db.scalar(
        select(JobAttempt)
        .execution_options(populate_existing=True)
        .where(JobAttempt.job_id == job_id, JobAttempt.claim_token == claim_token)
        .with_for_update()
    )
    if attempt is None:
        raise ClaimLostError("the worker claim has no matching attempt record")
    return attempt


def _close_attempt(
    db: OrmSession,
    job: IngestionJob,
    claim_token: str | None,
    outcome: str,
    failure_code: str | None,
    ended_at: datetime,
) -> None:
    if not claim_token:
        return
    attempt = _attempt_for_claim(db, job.id, claim_token)
    if attempt.ended_at is None:
        attempt.ended_at = ended_at
        attempt.outcome = outcome
        attempt.failure_code = failure_code
