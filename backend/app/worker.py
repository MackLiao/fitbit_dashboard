"""Separate durable worker entry points; the FastAPI process never starts these loops."""

from __future__ import annotations

import signal
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from app.exports import claim_next_export_job, process_claimed_export_job
from app.google_connection import GoogleConnectionError
from app.google_sync import process_google_sync, schedule_due_google_sources
from app.ingestion import ArchiveFormatError, parse_synthetic_archive
from app.jobs import (
    ClaimedJob,
    ClaimLostError,
    cancel_claim,
    claim_next_job,
    create_source_sync_job,
    fail_claim,
    heartbeat_claim,
    verify_claim,
)
from app.models import (
    ContributionKind,
    ExportJob,
    IngestionJob,
    JobKind,
    JobStatus,
    RawContribution,
    SourceConnection,
    SourceConnectionStatus,
    SourceProvider,
)
from app.providers import (
    ProviderProtocolError,
    ProviderTransientError,
    ProviderUnavailableError,
    build_mock_archive,
)
from app.publication import (
    PublicationAuthorizationError,
    PublicationValidationError,
    assert_collection_authorized,
    publish_contribution,
)
from app.storage import PrivateStorage, StoragePathError

if TYPE_CHECKING:
    from app.config import Settings


@dataclass(frozen=True)
class WorkerResult:
    job_id: uuid.UUID
    status: JobStatus | None
    failure_code: str | None = None


def process_claimed_job(
    session_factory: sessionmaker[OrmSession],
    storage: PrivateStorage,
    claim: ClaimedJob,
    *,
    allow_mock: bool = False,
    settings: Settings | None = None,
) -> WorkerResult:
    """Process a claim across short transactions and recheck it before publication.

    Fetch/parse happens outside the database transaction.  Fresh authorization and
    claim ownership are checked before fetch and again inside `publish_contribution`.
    """

    try:
        with session_factory() as db:
            provider = db.scalar(
                select(SourceConnection.provider)
                .join(IngestionJob, IngestionJob.source_connection_id == SourceConnection.id)
                .where(IngestionJob.id == claim.job_id)
            )
        if provider == SourceProvider.GOOGLE_HEALTH:
            if settings is None:
                raise ProviderUnavailableError("Google collection configuration is unavailable.")
            process_google_sync(session_factory, storage, claim, settings)
            return WorkerResult(job_id=claim.job_id, status=JobStatus.SUCCEEDED)
        kind, archive_bytes, provenance = _prepare_input(
            session_factory, storage, claim, allow_mock=allow_mock
        )
        contribution = parse_synthetic_archive(archive_bytes)
        record_count = (
            len(contribution.steps)
            + len(contribution.heart_rate)
            + len(contribution.sleep_sessions)
        )
        if kind == JobKind.SYNC_SOURCE:
            _attach_source_raw_contribution(
                session_factory,
                storage,
                claim,
                archive_bytes,
                contribution.source_label,
                record_count,
            )
        else:
            # `parse_synthetic_archive` accepts only manifest.synthetic=true.
            # API writers assign the field before enqueueing, while a legacy or
            # direct queued archive receives this verified classification here.
            _record_import_count(
                session_factory,
                claim,
                record_count,
                is_synthetic=True,
            )
        _heartbeat(session_factory, claim)
        with session_factory() as db:
            try:
                publish_contribution(db, storage, claim, contribution, provenance=provenance)
                db.commit()
                return WorkerResult(job_id=claim.job_id, status=JobStatus.SUCCEEDED)
            except Exception:
                db.rollback()
                raise
    except GoogleConnectionError:
        return _fail_after_error(
            session_factory, claim, "google_reconnect_required", transient=False
        )
    except PublicationAuthorizationError:
        return _cancel_after_error(session_factory, claim, "collection_not_authorized")
    except (ArchiveFormatError, PublicationValidationError) as error:
        return _fail_after_error(
            session_factory,
            claim,
            "archive_invalid",
            transient=False,
            detail=_safe_validation_detail(error),
        )
    except ProviderUnavailableError as error:
        return _fail_after_error(
            session_factory,
            claim,
            "provider_unavailable",
            transient=False,
            detail=_safe_provider_detail(error),
        )
    except ProviderProtocolError:
        return _fail_after_error(session_factory, claim, "provider_protocol", transient=False)
    except StoragePathError:
        return _fail_after_error(
            session_factory, claim, "private_storage_unavailable", transient=False
        )
    except ProviderTransientError:
        return _fail_after_error(session_factory, claim, "provider_transient", transient=True)
    except ClaimLostError:
        return WorkerResult(job_id=claim.job_id, status=None, failure_code="claim_lost")
    except Exception:
        return _fail_after_error(session_factory, claim, "worker_internal", transient=True)


def schedule_due_mock_sources(
    session_factory: sessionmaker[OrmSession],
    *,
    now: datetime | None = None,
    allow_mock: bool,
    interval: timedelta = timedelta(hours=24),
    limit: int = 100,
) -> int:
    """Durably queue due mock syncs without starting any scheduler in the API."""

    if not allow_mock:
        return 0
    scheduled = 0
    scheduled_at = now or datetime.now(UTC)
    with session_factory() as db:
        try:
            candidates = list(
                db.scalars(
                    select(SourceConnection.id)
                    .where(
                        SourceConnection.provider == SourceProvider.MOCK,
                        SourceConnection.status == SourceConnectionStatus.ACTIVE,
                        or_(
                            SourceConnection.next_sync_at.is_(None),
                            SourceConnection.next_sync_at <= scheduled_at,
                        ),
                    )
                    .order_by(SourceConnection.next_sync_at.nullsfirst(), SourceConnection.id)
                    .limit(limit)
                )
            )
            for connection_id in candidates:
                source_view = db.get(SourceConnection, connection_id)
                if source_view is None:
                    continue
                try:
                    assert_collection_authorized(db, source_view.participant_id)
                except PublicationAuthorizationError:
                    source = db.scalar(
                        select(SourceConnection)
                        .execution_options(populate_existing=True)
                        .where(SourceConnection.id == connection_id)
                        .with_for_update(skip_locked=True)
                    )
                    if source is not None and source.status == SourceConnectionStatus.ACTIVE:
                        source.last_error_code = "collection_not_authorized"
                        # Keep active sources on a bounded authorization-recheck
                        # cadence. A restored account, study, consent, or sharing
                        # setting can then resume collection without a manual
                        # reconnect, while a denied source never spins hot.
                        source.next_sync_at = scheduled_at + interval
                    continue
                source = db.scalar(
                    select(SourceConnection)
                    .execution_options(populate_existing=True)
                    .where(SourceConnection.id == connection_id)
                    .with_for_update(skip_locked=True)
                )
                if (
                    source is None
                    or source.status != SourceConnectionStatus.ACTIVE
                    or (source.next_sync_at is not None and source.next_sync_at > scheduled_at)
                ):
                    continue
                already_queued = db.scalar(
                    select(IngestionJob.id).where(
                        IngestionJob.source_connection_id == source.id,
                        IngestionJob.kind == JobKind.SYNC_SOURCE,
                        IngestionJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
                    )
                )
                if already_queued is None:
                    create_source_sync_job(db, source.participant_id, source.id)
                    scheduled += 1
                source.last_error_code = None
                source.next_sync_at = scheduled_at + interval
            db.commit()
        except Exception:
            db.rollback()
            raise
    return scheduled


def run_worker_once(settings: Settings, *, schedule_sources: bool = True) -> WorkerResult | None:
    """Claim one eligible job by stable global ``(created_at, id)`` order.

    A due ``next_run_at`` or expired lease makes a job eligible; it does not
    change priority. The queue-specific claims use the same ordering, while
    ``SKIP LOCKED`` permits another eligible item when a concurrent worker owns
    the earliest row.
    """

    from app.db import create_database_engine, create_session_factory

    engine = create_database_engine(settings)
    session_factory = create_session_factory(engine)
    storage = PrivateStorage(settings.private_storage_root)
    allow_mock = _synthetic_mode_enabled(settings)
    try:
        if schedule_sources:
            schedule_due_google_sources(session_factory, settings)
            schedule_due_mock_sources(
                session_factory,
                allow_mock=allow_mock,
                interval=timedelta(minutes=settings.mock_sync_interval_minutes),
            )
        with session_factory() as db:
            try:
                claimed_at = datetime.now(UTC)
                ingestion_candidate = db.execute(
                    select(IngestionJob.created_at, IngestionJob.id)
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
                ).one_or_none()
                export_candidate = db.execute(
                    select(ExportJob.created_at, ExportJob.id)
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
                ).one_or_none()
                prefer_export = export_candidate is not None and (
                    ingestion_candidate is None
                    or (export_candidate[0], export_candidate[1].int)
                    < (ingestion_candidate[0], ingestion_candidate[1].int)
                )
                claim = None if prefer_export else claim_next_job(db, now=claimed_at)
                export_claim = claim_next_export_job(db, now=claimed_at) if prefer_export else None
                # A concurrently claimed preferred job must not make an older
                # job from the other queue wait for another worker invocation.
                if claim is None and export_claim is None:
                    claim = claim_next_job(db, now=claimed_at)
                if claim is None and export_claim is None:
                    export_claim = claim_next_export_job(db, now=claimed_at)
                db.commit()
            except Exception:
                db.rollback()
                raise
        if claim is not None:
            return process_claimed_job(
                session_factory, storage, claim, allow_mock=allow_mock, settings=settings
            )
        if export_claim is not None:
            result = process_claimed_export_job(session_factory, storage, export_claim)
            return WorkerResult(
                job_id=result.job_id, status=result.status, failure_code=result.failure_code
            )
        if claim is None:
            return None
    finally:
        engine.dispose()


def run_worker_drain(settings: Settings, *, max_jobs: int | None = None) -> int:
    """Process due jobs until the queue is empty or an explicit bounded count is reached."""

    processed = 0
    while max_jobs is None or processed < max_jobs:
        result = run_worker_once(settings)
        if result is None:
            break
        processed += 1
    return processed


def run_worker_loop(settings: Settings, *, poll_seconds: float = 5.0) -> None:
    """Run until SIGINT/SIGTERM, finishing only the current short operation gracefully."""

    stop_requested = threading.Event()

    def request_stop(*_: object) -> None:
        stop_requested.set()

    previous_int = signal.signal(signal.SIGINT, request_stop)
    previous_term = signal.signal(signal.SIGTERM, request_stop)
    try:
        while not stop_requested.is_set():
            result = run_worker_once(settings)
            if result is None:
                stop_requested.wait(max(0.1, poll_seconds))
    finally:
        signal.signal(signal.SIGINT, previous_int)
        signal.signal(signal.SIGTERM, previous_term)


def _prepare_input(
    session_factory: sessionmaker[OrmSession],
    storage: PrivateStorage,
    claim: ClaimedJob,
    *,
    allow_mock: bool,
) -> tuple[JobKind, bytes, object]:
    with session_factory() as db:
        try:
            job = verify_claim(db, claim)
            assert_collection_authorized(db, job.participant_id)
            if job.kind == JobKind.IMPORT_ARCHIVE:
                if not allow_mock:
                    raise ProviderUnavailableError(
                        "Synthetic archive import is disabled outside demo mode."
                    )
                if job.raw_contribution_id is None:
                    raise PublicationValidationError("Import job has no raw contribution.")
                raw = db.get(RawContribution, job.raw_contribution_id)
                if raw is None:
                    raise PublicationValidationError("Import raw contribution is unavailable.")
                path = raw.relative_path
                provenance = _provenance_for_kind(raw.kind)
                db.commit()
                return job.kind, storage.read_bytes(path), provenance
            if job.kind != JobKind.SYNC_SOURCE or job.source_connection_id is None:
                raise PublicationValidationError("Job kind is unsupported.")
            connection = db.scalar(
                select(SourceConnection)
                .execution_options(populate_existing=True)
                .where(SourceConnection.id == job.source_connection_id)
                .with_for_update()
            )
            if connection is None or connection.status != SourceConnectionStatus.ACTIVE:
                raise PublicationAuthorizationError("The source connection is disconnected.")
            if connection.provider != SourceProvider.MOCK:
                raise ProviderUnavailableError("The configured provider cannot run in this worker.")
            if not allow_mock:
                raise ProviderUnavailableError(
                    "Synthetic mock collection is disabled outside demo mode."
                )
            connection_id = connection.id
            db.commit()
            return (
                job.kind,
                build_mock_archive(connection_id),
                _provenance_for_source(connection.provider),
            )
        except Exception:
            db.rollback()
            raise


def _attach_source_raw_contribution(
    session_factory: sessionmaker[OrmSession],
    storage: PrivateStorage,
    claim: ClaimedJob,
    payload: bytes,
    source_label: str,
    record_count: int,
) -> None:
    stored = storage.write_raw(payload, suffix=".zip")
    with session_factory() as db:
        try:
            job = verify_claim(db, claim)
            assert_collection_authorized(db, job.participant_id)
            if job.source_connection_id is None:
                raise PublicationValidationError("Source sync job has no connection.")
            connection = db.scalar(
                select(SourceConnection)
                .execution_options(populate_existing=True)
                .where(SourceConnection.id == job.source_connection_id)
                .with_for_update()
            )
            if connection is None or connection.status != SourceConnectionStatus.ACTIVE:
                raise PublicationAuthorizationError("The source connection is disconnected.")
            existing = db.scalar(
                select(RawContribution)
                .where(
                    RawContribution.participant_id == job.participant_id,
                    RawContribution.content_digest == stored.content_digest,
                    RawContribution.kind == ContributionKind.SOURCE_SYNC,
                )
                .with_for_update()
            )
            if existing is None:
                existing = RawContribution(
                    participant_id=job.participant_id,
                    source_connection_id=job.source_connection_id,
                    kind=ContributionKind.SOURCE_SYNC,
                    content_digest=stored.content_digest,
                    relative_path=stored.relative_path,
                    source_label=source_label,
                    parser_version="fitbit-research-export/v1",
                    is_synthetic=connection.provider == SourceProvider.MOCK,
                    record_count=record_count,
                )
                db.add(existing)
                db.flush()
            elif existing.record_count is None:
                existing.record_count = record_count
            job.raw_contribution_id = existing.id
            db.commit()
        except Exception:
            db.rollback()
            raise


def _record_import_count(
    session_factory: sessionmaker[OrmSession],
    claim: ClaimedJob,
    record_count: int,
    *,
    is_synthetic: bool,
) -> None:
    with session_factory() as db:
        try:
            job = verify_claim(db, claim)
            if job.raw_contribution_id is None:
                raise PublicationValidationError("Import job has no raw contribution.")
            raw = db.scalar(
                select(RawContribution)
                .execution_options(populate_existing=True)
                .where(RawContribution.id == job.raw_contribution_id)
                .with_for_update()
            )
            if raw is None:
                raise PublicationValidationError("Import raw contribution is unavailable.")
            if raw.is_synthetic is None:
                raw.is_synthetic = is_synthetic
            elif raw.is_synthetic is not is_synthetic:
                raise PublicationValidationError(
                    "Import raw contribution classification conflicts with its verified archive."
                )
            raw.record_count = record_count
            db.commit()
        except Exception:
            db.rollback()
            raise


def _heartbeat(session_factory: sessionmaker[OrmSession], claim: ClaimedJob) -> None:
    with session_factory() as db:
        try:
            heartbeat_claim(db, claim, checkpoint={"normalized": 1})
            db.commit()
        except Exception:
            db.rollback()
            raise


def _cancel_after_error(
    session_factory: sessionmaker[OrmSession], claim: ClaimedJob, code: str
) -> WorkerResult:
    with session_factory() as db:
        try:
            job = cancel_claim(db, claim, code=code)
            if job.source_connection_id:
                source = db.scalar(
                    select(SourceConnection)
                    .where(SourceConnection.id == job.source_connection_id)
                    .with_for_update()
                )
                if source and source.provider == SourceProvider.GOOGLE_HEALTH:
                    source.last_error_code = code
            db.commit()
            return WorkerResult(job_id=claim.job_id, status=job.status, failure_code=code)
        except ClaimLostError:
            db.rollback()
            return WorkerResult(job_id=claim.job_id, status=None, failure_code="claim_lost")
        except Exception:
            db.rollback()
            raise


def _fail_after_error(
    session_factory: sessionmaker[OrmSession],
    claim: ClaimedJob,
    code: str,
    *,
    transient: bool,
    detail: str | None = None,
) -> WorkerResult:
    with session_factory() as db:
        try:
            job = fail_claim(db, claim, code=code, transient=transient, detail=detail)
            if job.source_connection_id:
                source = db.scalar(
                    select(SourceConnection)
                    .where(SourceConnection.id == job.source_connection_id)
                    .with_for_update()
                )
                if source and source.provider == SourceProvider.GOOGLE_HEALTH:
                    source.last_error_code = code
                    if code == "google_reconnect_required":
                        source.status = SourceConnectionStatus.ERROR
                        source.next_sync_at = None
            db.commit()
            return WorkerResult(job_id=claim.job_id, status=job.status, failure_code=code)
        except ClaimLostError:
            db.rollback()
            return WorkerResult(job_id=claim.job_id, status=None, failure_code="claim_lost")
        except Exception:
            db.rollback()
            raise


def _safe_validation_detail(error: ArchiveFormatError | PublicationValidationError) -> str:
    """Keep parser/publication guidance actionable without preserving raw records or tracebacks."""

    normalized = " ".join(str(error).split())
    return normalized[:500] or "The contribution is invalid."


def _safe_provider_detail(error: ProviderUnavailableError) -> str:
    """Provider-unavailable errors are controlled application messages, never transport bodies."""

    return " ".join(str(error).split())[:500] or "The configured provider is unavailable."


def _provenance_for_kind(kind: ContributionKind):
    from app.models import ProvenanceKind

    return ProvenanceKind.UPLOAD if kind == ContributionKind.UPLOAD else ProvenanceKind.MOCK


def _provenance_for_source(provider: SourceProvider):
    from app.models import ProvenanceKind

    return ProvenanceKind.MOCK if provider == SourceProvider.MOCK else ProvenanceKind.GOOGLE_HEALTH


def _synthetic_mode_enabled(settings: Settings) -> bool:
    return bool(settings.demo_mode and settings.app_env != "production")
