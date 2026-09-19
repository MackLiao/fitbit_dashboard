"""Atomic current-dataset publication from fully normalized contributions.

This module is deliberately independent of HTTP and providers.  Upload workers,
mock sync, and later demo/raw seeding all use the same publication entry points.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import islice

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import selectinload

from app.jobs import ClaimedJob, complete_claim, verify_claim
from app.models import (
    ConsentRecord,
    ConsentStatus,
    CurrentDailySummary,
    CurrentDatasetPartition,
    CurrentObservationIdentity,
    CurrentSleepSession,
    DailySummaryRevision,
    DatasetPartition,
    Enrollment,
    EnrollmentStatus,
    IngestionJob,
    MetricName,
    Participant,
    PartitionMetric,
    ProvenanceKind,
    SleepSessionRevision,
    SleepStageRevision,
    SleepStagesStatus,
    SleepType,
    SourceConnection,
    SourceConnectionStatus,
    Study,
    User,
)
from app.normalization import (
    MAX_INTERVAL_DURATION,
    QUALITY_CONFLICT,
    HeartRateSample,
    InputLineage,
    NormalizedContribution,
    SleepSession,
    StepInterval,
)
from app.storage import PrivateStorage

INT64_MAX = (1 << 63) - 1


class PublicationValidationError(ValueError):
    """The full contribution is invalid and must not alter current data."""


class PublicationAuthorizationError(PermissionError):
    """Collection was revoked, a user became inactive, or a source disconnected."""


@dataclass(frozen=True)
class PublicationReport:
    published_partitions: int
    published_sleep_sessions: int
    deduplicated_observations: int


@dataclass(frozen=True)
class CurrentDatasetSelection:
    partition: DatasetPartition
    summary: DailySummaryRevision


@dataclass(frozen=True)
class CanonicalSleepSelection:
    """One current physical sleep session after cross-source equivalence resolution."""

    session: SleepSessionRevision
    contributing_revision_ids: tuple[uuid.UUID, ...]
    input_lineage: InputLineage
    conflict: bool


def select_current_dataset(
    db: OrmSession, participant_id: uuid.UUID, metric: PartitionMetric, local_date: date
) -> CurrentDatasetSelection | None:
    """Return a current immutable partition and its matching current summary.

    This is a database-only selection primitive.  Caller authorization belongs at
    the API/query boundary before it resolves private partition paths.
    """

    row = db.execute(
        select(DatasetPartition, DailySummaryRevision)
        .execution_options(populate_existing=True)
        .select_from(CurrentDatasetPartition)
        .join(DatasetPartition, DatasetPartition.id == CurrentDatasetPartition.partition_id)
        .join(
            CurrentDailySummary,
            (
                (CurrentDailySummary.participant_id == CurrentDatasetPartition.participant_id)
                & (CurrentDailySummary.metric == MetricName(metric.value))
                & (CurrentDailySummary.local_date == CurrentDatasetPartition.local_date)
            ),
        )
        .join(
            DailySummaryRevision,
            (DailySummaryRevision.id == CurrentDailySummary.summary_revision_id)
            & (DailySummaryRevision.partition_id == DatasetPartition.id),
        )
        .where(
            CurrentDatasetPartition.participant_id == participant_id,
            CurrentDatasetPartition.metric == metric,
            CurrentDatasetPartition.local_date == local_date,
        )
    ).one_or_none()
    if row is None:
        return None
    partition, summary = row
    return CurrentDatasetSelection(partition=partition, summary=summary)


def publish_contribution(
    db: OrmSession,
    storage: PrivateStorage,
    claim: ClaimedJob,
    contribution: NormalizedContribution,
    *,
    provenance: ProvenanceKind,
) -> PublicationReport:
    """Publish all current partition, summary, and sleep changes in one transaction.

    Files are immutable and may be staged before commit.  If validation or fresh
    authorization fails, no current pointer changes are flushed/committed.
    """

    job = verify_claim(db, claim)
    participant = _lock_collection_scope(db, job)
    contribution = _tag_contribution_input(contribution, provenance, job.raw_contribution_id)
    connection: SourceConnection | None = None
    if job.source_connection_id is not None:
        connection = db.scalar(
            select(SourceConnection)
            .execution_options(populate_existing=True)
            .where(SourceConnection.id == job.source_connection_id)
            .with_for_update()
        )
        if connection is None or connection.status != SourceConnectionStatus.ACTIVE:
            raise PublicationAuthorizationError("The source connection is disconnected.")

    published_partitions, deduplicated = _publish_metric(
        db,
        storage,
        participant.id,
        job,
        PartitionMetric.STEPS,
        contribution.steps,
        provenance,
    )
    heart_rate_partitions, heart_rate_deduplicated = _publish_metric(
        db,
        storage,
        participant.id,
        job,
        PartitionMetric.HEART_RATE,
        contribution.heart_rate,
        provenance,
    )
    published_sleep_sessions = _publish_sleep_sessions(
        db,
        participant.id,
        job,
        contribution.sleep_sessions,
        provenance,
    )
    if connection is not None:
        connection.last_synced_at = datetime.now(UTC)
        connection.last_error_code = None
    complete_claim(
        db,
        claim,
        result_counts={
            "partitions": published_partitions + heart_rate_partitions,
            "sleep_sessions": published_sleep_sessions,
            "deduplicated": deduplicated + heart_rate_deduplicated,
        },
    )
    return PublicationReport(
        published_partitions=published_partitions + heart_rate_partitions,
        published_sleep_sessions=published_sleep_sessions,
        deduplicated_observations=deduplicated + heart_rate_deduplicated,
    )


def _tag_contribution_input(
    contribution: NormalizedContribution,
    provenance: ProvenanceKind,
    raw_contribution_id: uuid.UUID | None,
) -> NormalizedContribution:
    """Attach server-derived input provenance before reconciliation touches observations."""

    input_item: InputLineage = (
        (provenance.value, str(raw_contribution_id) if raw_contribution_id else None),
    )

    def tag(row: StepInterval | HeartRateSample | SleepSession):
        return replace(
            row,
            input_lineage=_canonical_input_lineage((*row.input_lineage, *input_item)),
        )

    return replace(
        contribution,
        steps=tuple(tag(row) for row in contribution.steps),
        heart_rate=tuple(tag(row) for row in contribution.heart_rate),
        sleep_sessions=tuple(tag(row) for row in contribution.sleep_sessions),
    )


def publish_demo_daily_summary(
    db: OrmSession,
    participant_id: uuid.UUID,
    metric: MetricName,
    local_date: date,
    *,
    value_integer: int | None = None,
    value_decimal: Decimal | None = None,
    observed_count: int | None = None,
) -> DailySummaryRevision:
    """Publish explicit daily-only synthetic history without inventing raw detail."""

    if metric not in {MetricName.STEPS, MetricName.HEART_RATE, MetricName.SLEEP}:
        raise ValueError("unsupported daily summary metric")
    if observed_count is not None and (type(observed_count) is not int or observed_count < 0):
        raise ValueError("observed_count must be non-negative")
    if value_integer is not None and (
        type(value_integer) is not int or not -INT64_MAX - 1 <= value_integer <= INT64_MAX
    ):
        raise ValueError("value_integer must fit signed 64-bit storage")
    _lock_participant(db, participant_id)
    return _replace_daily_summary(
        db,
        participant_id,
        metric,
        local_date,
        value_integer=value_integer,
        value_decimal=value_decimal,
        observed_count=observed_count,
        raw_observation_count=None,
        conflict_count=0,
        provenance=ProvenanceKind.DEMO_SUMMARY,
        input_lineage=((ProvenanceKind.DEMO_SUMMARY.value, None),),
        partition_id=None,
    )


def _lock_collection_scope(db: OrmSession, job: IngestionJob) -> Participant:
    return assert_collection_authorized(db, job.participant_id)


def assert_collection_authorized(db: OrmSession, participant_id: uuid.UUID) -> Participant:
    """Lock fresh account/enrollment rows and require one collection-eligible study."""

    db.flush()
    participant = _lock_participant(db, participant_id)
    user = db.scalar(
        select(User)
        .execution_options(populate_existing=True)
        .where(User.id == participant.user_id)
        .with_for_update()
    )
    if user is None or not user.is_active:
        raise PublicationAuthorizationError("The participant account is no longer active.")
    enrollments = list(
        db.execute(
            select(Enrollment, Study)
            .execution_options(populate_existing=True)
            .join(Study, Study.id == Enrollment.study_id)
            .where(
                Enrollment.participant_id == participant.id,
                Enrollment.status == EnrollmentStatus.ACTIVE,
                Enrollment.is_eligible.is_(True),
                Enrollment.sharing_enabled.is_(True),
            )
            .with_for_update(of=(Enrollment, Study))
        )
    )
    for enrollment, study in enrollments:
        if not study.is_active:
            continue
        consent = db.scalar(
            select(ConsentRecord)
            .execution_options(populate_existing=True)
            .where(ConsentRecord.enrollment_id == enrollment.id)
            .order_by(ConsentRecord.revision.desc())
            .limit(1)
        )
        if consent is not None and consent.status == ConsentStatus.GRANTED:
            return participant
    raise PublicationAuthorizationError(
        "An active eligible consented sharing enrollment is required for collection."
    )


def _lock_participant(db: OrmSession, participant_id: uuid.UUID) -> Participant:
    participant = db.scalar(
        select(Participant)
        .execution_options(populate_existing=True)
        .where(Participant.id == participant_id)
        .with_for_update()
    )
    if participant is None:
        raise PublicationAuthorizationError("The participant no longer exists.")
    return participant


def _publish_metric(
    db: OrmSession,
    storage: PrivateStorage,
    participant_id: uuid.UUID,
    job: IngestionJob,
    metric: PartitionMetric,
    incoming: Sequence[StepInterval] | Sequence[HeartRateSample],
    provenance: ProvenanceKind,
) -> tuple[int, int]:
    if not incoming:
        return 0, 0
    identities = _load_identities(db, participant_id, metric, incoming)
    candidate_dates = {row.local_date for row in incoming}
    for identity in identities.values():
        candidate_dates.add(identity.local_date)
    candidate_dates.update(_nearby_dates(candidate_dates))
    current_pointers = _load_current_pointers(
        db,
        participant_id,
        metric,
        candidate_dates,
        {identity.partition_id for identity in identities.values() if identity.partition_id},
    )
    original_rows = _read_current_rows(db, storage, metric, current_pointers)
    reconciled, deduplicated = _reconcile_rows(metric, original_rows, incoming, identities)
    _validate_metric_rows(metric, reconciled)
    changed_dates = {
        local_day
        for local_day in set(original_rows).union(reconciled)
        if _row_sequence_digest(metric, original_rows.get(local_day, ()))
        != _row_sequence_digest(metric, reconciled.get(local_day, ()))
    }
    if not changed_dates:
        _refresh_identity_revisions_without_partition_changes(db, identities, incoming)
        return 0, deduplicated

    changed_partition_ids = {pointer.partition_id for pointer in current_pointers.values()}
    existing_identity_rows = _load_identities_for_partitions(
        db, participant_id, metric, changed_partition_ids
    )
    published_by_date: dict[date, DatasetPartition] = {}
    for local_day in sorted(changed_dates):
        rows = reconciled.get(local_day, ())
        pointer = current_pointers.get(local_day)
        if not rows:
            if pointer is not None:
                db.delete(pointer)
            _remove_current_daily_summary(db, participant_id, MetricName(metric.value), local_day)
            continue
        input_lineage = _input_lineage_from_rows(rows)
        partition_provenance = _provenance_from_input_lineage(input_lineage, fallback=provenance)
        stored = storage.write_partition(participant_id, metric.value, local_day, rows)
        revision = _next_partition_revision(db, participant_id, metric, local_day)
        partition = DatasetPartition(
            participant_id=participant_id,
            metric=metric,
            local_date=local_day,
            revision=revision,
            relative_path=stored.relative_path,
            content_digest=stored.content_digest,
            row_count=stored.row_count,
            conflict_count=sum(bool(row.quality_flags & QUALITY_CONFLICT) for row in rows),
            provenance=partition_provenance,
            input_lineage=_input_lineage_metadata(input_lineage),
            raw_contribution_id=_single_raw_contribution_id(input_lineage),
        )
        db.add(partition)
        db.flush()
        if pointer is None:
            pointer = CurrentDatasetPartition(
                participant_id=participant_id,
                metric=metric,
                local_date=local_day,
                partition_id=partition.id,
            )
            db.add(pointer)
        else:
            pointer.partition_id = partition.id
        published_by_date[local_day] = partition
        _publish_metric_summary(
            db,
            participant_id,
            metric,
            local_day,
            rows,
            partition,
            partition_provenance,
            input_lineage,
        )
    db.flush()
    _refresh_current_identities(
        db,
        participant_id,
        metric,
        reconciled,
        existing_identity_rows,
        published_by_date,
        current_pointers,
    )
    return len(published_by_date), deduplicated


def _load_identities(
    db: OrmSession,
    participant_id: uuid.UUID,
    metric: PartitionMetric,
    rows: Sequence[StepInterval] | Sequence[HeartRateSample],
) -> dict[tuple[str, str], CurrentObservationIdentity]:
    keys = sorted({(row.source_origin, row.source_key) for row in rows})
    loaded: dict[tuple[str, str], CurrentObservationIdentity] = {}
    for batch in _chunks(keys, 500):
        statement = (
            select(CurrentObservationIdentity)
            .execution_options(populate_existing=True)
            .where(
                CurrentObservationIdentity.participant_id == participant_id,
                CurrentObservationIdentity.metric == metric,
                tuple_(
                    CurrentObservationIdentity.source_origin,
                    CurrentObservationIdentity.source_key,
                ).in_(batch),
            )
            .with_for_update()
        )
        for identity in db.scalars(statement):
            loaded[(identity.source_origin, identity.source_key)] = identity
    return loaded


def _load_current_pointers(
    db: OrmSession,
    participant_id: uuid.UUID,
    metric: PartitionMetric,
    candidate_dates: set[date],
    identity_partition_ids: set[uuid.UUID],
) -> dict[date, CurrentDatasetPartition]:
    conditions = []
    if candidate_dates:
        conditions.append(CurrentDatasetPartition.local_date.in_(candidate_dates))
    if identity_partition_ids:
        conditions.append(CurrentDatasetPartition.partition_id.in_(identity_partition_ids))
    if not conditions:
        return {}
    statement = (
        select(CurrentDatasetPartition)
        .execution_options(populate_existing=True)
        .where(
            CurrentDatasetPartition.participant_id == participant_id,
            CurrentDatasetPartition.metric == metric,
            or_(*conditions),
        )
        .with_for_update()
    )
    return {pointer.local_date: pointer for pointer in db.scalars(statement)}


def _read_current_rows(
    db: OrmSession,
    storage: PrivateStorage,
    metric: PartitionMetric,
    pointers: dict[date, CurrentDatasetPartition],
) -> dict[date, list[StepInterval] | list[HeartRateSample]]:
    rows: dict[date, list[StepInterval] | list[HeartRateSample]] = {}
    for local_day, pointer in pointers.items():
        partition = db.get(DatasetPartition, pointer.partition_id)
        if partition is None:
            raise PublicationValidationError("A current partition pointer is invalid.")
        if metric == PartitionMetric.STEPS:
            loaded = storage.read_steps(partition.relative_path)
        else:
            loaded = storage.read_heart_rate(partition.relative_path)
        if any(row.local_date != local_day for row in loaded):
            raise PublicationValidationError(
                "A current partition has an invalid local-date boundary."
            )
        rows[local_day] = loaded
    return rows


def _reconcile_rows(
    metric: PartitionMetric,
    original_rows: dict[date, list[StepInterval] | list[HeartRateSample]],
    incoming: Sequence[StepInterval] | Sequence[HeartRateSample],
    identities: dict[tuple[str, str], CurrentObservationIdentity],
) -> tuple[dict[date, list[StepInterval] | list[HeartRateSample]], int]:
    """Reconcile source revisions before resolving cross-source equivalence/conflict."""

    rows = {local_day: list(values) for local_day, values in original_rows.items()}
    all_rows = [row for values in rows.values() for row in values]
    by_identity = {(row.source_origin, row.source_key): row for row in all_rows}
    deduplicated = 0
    for candidate in sorted(
        incoming,
        key=lambda row: (
            row.source_origin,
            row.source_key,
            row.source_revision,
            _measurement_digest(row),
        ),
    ):
        key = (candidate.source_origin, candidate.source_key)
        existing = by_identity.get(key)
        identity = identities.get(key)
        existing_revision = (
            identity.source_revision
            if identity is not None
            else (existing.source_revision if existing is not None else None)
        )
        if existing_revision is None:
            by_identity[key] = candidate
            continue
        if candidate.source_revision > existing_revision:
            by_identity[key] = candidate
            continue
        if candidate.source_revision < existing_revision:
            deduplicated += 1
            continue
        if existing is None:
            by_identity[key] = candidate
            continue
        if _measurement_digest(candidate) == _measurement_digest(existing):
            deduplicated += 1
            continue
        winner, loser = _deterministic_winner(existing, candidate)
        by_identity[key] = _with_lineage(
            winner,
            _source_reference(loser),
            conflict=True,
            additional_input_lineage=loser.input_lineage,
        )
        deduplicated += 1

    reconciled_by_date: dict[date, list[StepInterval] | list[HeartRateSample]] = {}
    for row in by_identity.values():
        reconciled_by_date.setdefault(row.local_date, []).append(row)
    if metric == PartitionMetric.STEPS:
        flattened = [row for values in reconciled_by_date.values() for row in values]
        resolved, added_deduplicated = _resolve_step_overlaps(flattened)
    else:
        flattened = [row for values in reconciled_by_date.values() for row in values]
        resolved, added_deduplicated = _resolve_heart_rate_collisions(flattened)
    final: dict[date, list[StepInterval] | list[HeartRateSample]] = {}
    for row in resolved:
        final.setdefault(row.local_date, []).append(row)
    for values in final.values():
        values.sort(key=_row_sort_key)
    return final, deduplicated + added_deduplicated


def _resolve_step_overlaps(rows: list[StepInterval]) -> tuple[list[StepInterval], int]:
    resolved: list[StepInterval] = []
    deduplicated = 0
    for candidate in sorted(rows, key=_row_sort_key):
        if not resolved or candidate.start_time_utc >= resolved[-1].end_time_utc:
            resolved.append(candidate)
            continue
        # The sweep invariant is that resolved intervals are ordered and do not
        # partially overlap.  Therefore only the immediately preceding interval
        # can overlap this sorted candidate; no quadratic historical scan is
        # needed for a large accepted archive.
        index = len(resolved) - 1
        existing = resolved[index]
        same_interval = (
            candidate.start_time_utc == existing.start_time_utc
            and candidate.end_time_utc == existing.end_time_utc
        )
        if same_interval and candidate.count == existing.count:
            winner, loser = _deterministic_winner(existing, candidate)
            resolved[index] = _with_lineage(
                winner,
                _source_reference(loser),
                conflict=False,
                additional_input_lineage=loser.input_lineage,
            )
            deduplicated += 1
            continue
        if same_interval:
            winner, loser = _deterministic_winner(existing, candidate)
            resolved[index] = _with_lineage(
                winner,
                _source_reference(loser),
                conflict=True,
                additional_input_lineage=loser.input_lineage,
            )
            deduplicated += 1
            continue
        raise PublicationValidationError(
            "steps contain an ambiguous partial overlap; split or correct the source records."
        )
    return resolved, deduplicated


def _resolve_heart_rate_collisions(
    rows: list[HeartRateSample],
) -> tuple[list[HeartRateSample], int]:
    resolved: list[HeartRateSample] = []
    by_timestamp: dict[datetime, int] = {}
    deduplicated = 0
    for candidate in sorted(rows, key=_row_sort_key):
        index = by_timestamp.get(candidate.sample_time_utc)
        if index is None:
            by_timestamp[candidate.sample_time_utc] = len(resolved)
            resolved.append(candidate)
            continue
        existing = resolved[index]
        equivalent = (
            candidate.beats_per_minute == existing.beats_per_minute
            and candidate.offset_seconds == existing.offset_seconds
        )
        winner, loser = _deterministic_winner(existing, candidate)
        resolved[index] = _with_lineage(
            winner,
            _source_reference(loser),
            conflict=not equivalent,
            additional_input_lineage=loser.input_lineage,
        )
        deduplicated += 1
    return resolved, deduplicated


def _publish_metric_summary(
    db: OrmSession,
    participant_id: uuid.UUID,
    metric: PartitionMetric,
    local_day: date,
    rows: Sequence[StepInterval] | Sequence[HeartRateSample],
    partition: DatasetPartition,
    provenance: ProvenanceKind,
    input_lineage: InputLineage,
) -> DailySummaryRevision:
    conflict_count = sum(bool(row.quality_flags & QUALITY_CONFLICT) for row in rows)
    if metric == PartitionMetric.STEPS:
        step_rows = [row for row in rows if isinstance(row, StepInterval)]
        value_integer: int | None = sum(row.count for row in step_rows)
        value_decimal: Decimal | None = None
    else:
        heart_rows = [row for row in rows if isinstance(row, HeartRateSample)]
        value_integer = None
        value_decimal = Decimal(sum(row.beats_per_minute for row in heart_rows)) / Decimal(
            len(heart_rows)
        )
    return _replace_daily_summary(
        db,
        participant_id,
        MetricName(metric.value),
        local_day,
        value_integer=value_integer,
        value_decimal=value_decimal,
        observed_count=len(rows),
        raw_observation_count=len(rows),
        conflict_count=conflict_count,
        provenance=provenance,
        input_lineage=input_lineage,
        partition_id=partition.id,
    )


def _validate_metric_rows(
    metric: PartitionMetric,
    rows_by_date: dict[date, list[StepInterval] | list[HeartRateSample]],
) -> None:
    """Reject direct normalized input that cannot fit the reviewed Parquet/PG representations."""

    for local_day, rows in rows_by_date.items():
        step_total = 0
        for row in rows:
            if type(row.source_revision) is not int or not 0 <= row.source_revision <= INT64_MAX:
                raise PublicationValidationError(
                    "source_revision must fit non-negative signed 64-bit storage"
                )
            if metric == PartitionMetric.STEPS:
                if not isinstance(row, StepInterval):
                    raise PublicationValidationError(
                        "steps partition contains an invalid observation type"
                    )
                _validate_interval(
                    row.start_time_utc,
                    row.end_time_utc,
                    row.start_offset_seconds,
                    row.end_offset_seconds,
                    row.local_date,
                    "steps",
                )
                if type(row.count) is not int or not 0 <= row.count <= INT64_MAX:
                    raise PublicationValidationError(
                        "step count must fit non-negative signed 64-bit storage"
                    )
                step_total += row.count
                if step_total > INT64_MAX:
                    raise PublicationValidationError(
                        f"steps on {local_day.isoformat()} exceed signed 64-bit daily storage"
                    )
            else:
                if not isinstance(row, HeartRateSample):
                    raise PublicationValidationError(
                        "heart-rate partition contains an invalid observation type"
                    )
                if row.sample_time_utc.tzinfo is None:
                    raise PublicationValidationError("heart-rate timestamps must be timezone-aware")
                if (
                    type(row.offset_seconds) is not int
                    or not -64_800 <= row.offset_seconds <= 64_800
                ):
                    raise PublicationValidationError(
                        "heart-rate offset is outside supported bounds"
                    )
                if row.local_date != _local_date(row.sample_time_utc, row.offset_seconds):
                    raise PublicationValidationError(
                        "heart-rate local date does not match its original offset"
                    )
                if (
                    type(row.beats_per_minute) is not int
                    or not 0 <= row.beats_per_minute <= INT64_MAX
                ):
                    raise PublicationValidationError(
                        "heart-rate beats_per_minute must fit non-negative signed 64-bit storage"
                    )


def _validate_interval(
    start: datetime,
    end: datetime,
    start_offset: int,
    end_offset: int,
    expected_local_date: date,
    label: str,
) -> None:
    if start.tzinfo is None or end.tzinfo is None:
        raise PublicationValidationError(f"{label} timestamps must be timezone-aware")
    if end <= start:
        raise PublicationValidationError(f"{label} end_time must be after start_time")
    if end - start > MAX_INTERVAL_DURATION:
        raise PublicationValidationError(f"{label} interval exceeds the supported 36-hour duration")
    if type(start_offset) is not int or type(end_offset) is not int:
        raise PublicationValidationError(f"{label} offsets must be whole seconds")
    if not -64_800 <= start_offset <= 64_800 or not -64_800 <= end_offset <= 64_800:
        raise PublicationValidationError(f"{label} offsets are outside supported bounds")
    if expected_local_date != _local_date(start, start_offset):
        raise PublicationValidationError(f"{label} local date does not match its original offset")


def _local_date(instant: datetime, offset_seconds: int) -> date:
    return (instant.astimezone(UTC) + timedelta(seconds=offset_seconds)).date()


def _publish_sleep_sessions(
    db: OrmSession,
    participant_id: uuid.UUID,
    job: IngestionJob,
    incoming: Sequence[SleepSession],
    provenance: ProvenanceKind,
) -> int:
    if not incoming:
        return 0
    for candidate in incoming:
        _validate_sleep_session(candidate)
    current = _load_relevant_current_sleep_sessions(db, participant_id, incoming)
    candidates = _select_sleep_candidates(incoming)
    accepted: list[
        tuple[SleepSession, CurrentSleepSession | None, SleepSessionRevision | None]
    ] = []
    affected_days: set[date] = set()
    for candidate in candidates:
        key = (candidate.source_origin, candidate.source_key)
        pointer_and_revision = current.get(key)
        pointer = pointer_and_revision[0] if pointer_and_revision is not None else None
        existing = pointer_and_revision[1] if pointer_and_revision is not None else None
        candidate_digest = _sleep_digest(candidate)
        if existing is not None:
            if candidate.source_revision < existing.source_revision:
                continue
            if (
                candidate.source_revision == existing.source_revision
                and candidate_digest == existing.semantic_digest
            ):
                continue
            if (
                candidate.source_revision == existing.source_revision
                and candidate_digest > existing.semantic_digest
            ):
                continue
        accepted.append((candidate, pointer, existing))

    _validate_sleep_overlaps(current, accepted)
    published = 0
    for candidate, pointer, existing in accepted:
        candidate_digest = _sleep_digest(candidate)
        if existing is not None:
            affected_days.add(existing.end_local_date)
        affected_days.update(
            revision.end_local_date
            for _, revision in current.values()
            if (
                revision.start_time_utc == candidate.start_time_utc
                and revision.end_time_utc == candidate.end_time_utc
            )
        )
        revision = _next_sleep_revision(
            db, participant_id, candidate.source_origin, candidate.source_key
        )
        session_revision = SleepSessionRevision(
            participant_id=participant_id,
            source_origin=candidate.source_origin,
            source_key=candidate.source_key,
            revision=revision,
            source_revision=candidate.source_revision,
            semantic_digest=candidate_digest,
            start_time_utc=candidate.start_time_utc,
            end_time_utc=candidate.end_time_utc,
            start_offset_seconds=candidate.start_offset_seconds,
            end_offset_seconds=candidate.end_offset_seconds,
            end_local_date=candidate.end_local_date,
            sleep_type=SleepType(candidate.sleep_type),
            processed=candidate.processed,
            stages_status=SleepStagesStatus(candidate.stages_status),
            summary=candidate.summary,
            provenance=provenance,
            raw_contribution_id=job.raw_contribution_id,
            quality_flags=(
                QUALITY_CONFLICT
                if existing is not None and candidate.source_revision == existing.source_revision
                else 0
            ),
        )
        db.add(session_revision)
        db.flush()
        for position, stage in enumerate(candidate.stages):
            db.add(
                SleepStageRevision(
                    session_revision_id=session_revision.id,
                    position=position,
                    start_time_utc=stage.start_time_utc,
                    end_time_utc=stage.end_time_utc,
                    start_offset_seconds=stage.start_offset_seconds,
                    end_offset_seconds=stage.end_offset_seconds,
                    stage_type=stage.stage_type,
                )
            )
        if pointer is None:
            db.add(
                CurrentSleepSession(
                    participant_id=participant_id,
                    source_origin=candidate.source_origin,
                    source_key=candidate.source_key,
                    session_revision_id=session_revision.id,
                )
            )
        else:
            pointer.session_revision_id = session_revision.id
        affected_days.add(candidate.end_local_date)
        published += 1
    db.flush()
    for local_day in sorted(affected_days):
        _rebuild_sleep_summary(db, participant_id, local_day)
    return published


def _select_sleep_candidates(incoming: Sequence[SleepSession]) -> list[SleepSession]:
    """Keep the deterministic newest source-key version before publication."""

    selected: dict[tuple[str, str], SleepSession] = {}
    for candidate in incoming:
        key = (candidate.source_origin, candidate.source_key)
        existing = selected.get(key)
        if existing is None:
            selected[key] = candidate
            continue
        if candidate.source_revision > existing.source_revision:
            selected[key] = candidate
            continue
        if candidate.source_revision == existing.source_revision and _sleep_digest(
            candidate
        ) < _sleep_digest(existing):
            selected[key] = candidate
    return sorted(
        selected.values(),
        key=lambda item: (
            item.source_origin,
            item.source_key,
            item.source_revision,
            _sleep_digest(item),
        ),
    )


def _load_relevant_current_sleep_sessions(
    db: OrmSession, participant_id: uuid.UUID, incoming: Sequence[SleepSession]
) -> dict[tuple[str, str], tuple[CurrentSleepSession, SleepSessionRevision]]:
    """Lock source-key replacements and a bounded interval window for overlap checks."""

    keys = sorted({(item.source_origin, item.source_key) for item in incoming})
    earliest_start = min(item.start_time_utc for item in incoming)
    latest_end = max(item.end_time_utc for item in incoming)
    result: dict[tuple[str, str], tuple[CurrentSleepSession, SleepSessionRevision]] = {}
    # Current sleep sessions are duration-capped, so this envelope is sufficient
    # to find every potentially overlapping existing session without scanning a
    # participant's full history.
    statement = (
        select(CurrentSleepSession, SleepSessionRevision)
        .execution_options(populate_existing=True)
        .join(
            SleepSessionRevision,
            SleepSessionRevision.id == CurrentSleepSession.session_revision_id,
        )
        .options(selectinload(SleepSessionRevision.stages))
        .where(
            CurrentSleepSession.participant_id == participant_id,
            or_(
                tuple_(CurrentSleepSession.source_origin, CurrentSleepSession.source_key).in_(keys),
                (SleepSessionRevision.end_time_utc > earliest_start - MAX_INTERVAL_DURATION)
                & (SleepSessionRevision.start_time_utc < latest_end + MAX_INTERVAL_DURATION),
            ),
        )
        .with_for_update(of=CurrentSleepSession)
    )
    for pointer, revision in db.execute(statement).unique():
        result[(pointer.source_origin, pointer.source_key)] = (pointer, revision)
    return result


def _validate_sleep_overlaps(
    current: dict[tuple[str, str], tuple[CurrentSleepSession, SleepSessionRevision]],
    accepted: Sequence[
        tuple[SleepSession, CurrentSleepSession | None, SleepSessionRevision | None]
    ],
) -> None:
    """Allow exact physical duplicates, reject intervals that cannot be reconciled safely."""

    replacing_keys = {
        (candidate.source_origin, candidate.source_key) for candidate, _, _ in accepted
    }
    intervals: list[tuple[datetime, datetime]] = [
        (revision.start_time_utc, revision.end_time_utc)
        for key, (_, revision) in current.items()
        if key not in replacing_keys
    ]
    intervals.extend(
        (candidate.start_time_utc, candidate.end_time_utc) for candidate, _, _ in accepted
    )
    for index, (start, end) in enumerate(sorted(intervals)):
        for other_start, other_end in sorted(intervals)[index + 1 :]:
            if other_start >= end:
                break
            if start == other_start and end == other_end:
                continue
            raise PublicationValidationError(
                "sleep sessions contain an ambiguous partial overlap; correct the source records."
            )


def _validate_sleep_session(candidate: SleepSession) -> None:
    if (
        type(candidate.source_revision) is not int
        or not 0 <= candidate.source_revision <= INT64_MAX
    ):
        raise PublicationValidationError(
            "sleep source_revision must fit non-negative signed 64-bit storage"
        )
    _validate_interval(
        candidate.start_time_utc,
        candidate.end_time_utc,
        candidate.start_offset_seconds,
        candidate.end_offset_seconds,
        _local_date(candidate.start_time_utc, candidate.start_offset_seconds),
        "sleep",
    )
    if candidate.end_local_date != _local_date(
        candidate.end_time_utc, candidate.end_offset_seconds
    ):
        raise PublicationValidationError("sleep end local date does not match its original offset")
    if candidate.sleep_type not in {SleepType.CLASSIC.value, SleepType.STAGES.value}:
        raise PublicationValidationError("sleep type is unsupported")
    if candidate.stages_status not in {
        SleepStagesStatus.AVAILABLE.value,
        SleepStagesStatus.PENDING.value,
        SleepStagesStatus.UNAVAILABLE.value,
    }:
        raise PublicationValidationError("sleep stages status is unsupported")
    if candidate.stages_status == SleepStagesStatus.AVAILABLE.value and not candidate.processed:
        raise PublicationValidationError("available sleep stages require processed true")
    if candidate.stages_status == SleepStagesStatus.PENDING.value and candidate.processed:
        raise PublicationValidationError("pending sleep stages require processed false")
    if candidate.stages_status != SleepStagesStatus.AVAILABLE.value and candidate.stages:
        raise PublicationValidationError(
            "pending or unavailable sleep stages cannot include stage records"
        )
    if candidate.summary is not None:
        if type(candidate.summary) is not dict:
            raise PublicationValidationError("sleep summary must be an object")
        for name, value in candidate.summary.items():
            if name not in {"duration_minutes", "asleep_minutes", "awake_minutes"}:
                raise PublicationValidationError("sleep summary contains an unsupported field")
            if type(value) is not int or not 0 <= value <= INT64_MAX:
                raise PublicationValidationError(
                    "sleep summary values must fit non-negative signed 64-bit storage"
                )
    previous_end: datetime | None = None
    allowed_stage_types = {"awake", "deep", "light", "rem", "unknown", "asleep", "restless"}
    for stage in candidate.stages:
        if stage.stage_type not in allowed_stage_types:
            raise PublicationValidationError("sleep stage type is unsupported")
        if stage.start_time_utc.tzinfo is None or stage.end_time_utc.tzinfo is None:
            raise PublicationValidationError("sleep stage timestamps must be timezone-aware")
        if stage.end_time_utc <= stage.start_time_utc:
            raise PublicationValidationError("sleep stage end_time must be after start_time")
        if (
            stage.start_time_utc < candidate.start_time_utc
            or stage.end_time_utc > candidate.end_time_utc
        ):
            raise PublicationValidationError("sleep stage falls outside its session")
        if previous_end is not None and stage.start_time_utc < previous_end:
            raise PublicationValidationError("sleep stages overlap")
        previous_end = stage.end_time_utc


def select_current_sleep_sessions(
    db: OrmSession, participant_id: uuid.UUID, local_day: date
) -> list[CanonicalSleepSelection]:
    """Return canonical current sessions for one end-local-date.

    Exact physical sessions from several sources stay as immutable source revisions,
    but this selector exposes one deterministic canonical session and the complete
    server-derived input lineage for charting and later exports.
    """

    day_rows = list(
        db.scalars(
            select(SleepSessionRevision)
            .execution_options(populate_existing=True)
            .join(
                CurrentSleepSession,
                CurrentSleepSession.session_revision_id == SleepSessionRevision.id,
            )
            .options(selectinload(SleepSessionRevision.stages))
            .where(
                CurrentSleepSession.participant_id == participant_id,
                SleepSessionRevision.end_local_date == local_day,
            )
            .order_by(
                SleepSessionRevision.start_time_utc,
                SleepSessionRevision.end_time_utc,
                SleepSessionRevision.id,
            )
        )
    )
    if not day_rows:
        return []
    exact_intervals = {(row.start_time_utc, row.end_time_utc) for row in day_rows}
    # A source can describe the same UTC sleep session with a different end
    # offset/local date.  Load those exact peers before canonicalizing so the
    # session appears only on the deterministic canonical revision's end date.
    rows = list(
        db.scalars(
            select(SleepSessionRevision)
            .execution_options(populate_existing=True)
            .join(
                CurrentSleepSession,
                CurrentSleepSession.session_revision_id == SleepSessionRevision.id,
            )
            .options(selectinload(SleepSessionRevision.stages))
            .where(
                CurrentSleepSession.participant_id == participant_id,
                tuple_(
                    SleepSessionRevision.start_time_utc,
                    SleepSessionRevision.end_time_utc,
                ).in_(sorted(exact_intervals)),
            )
            .order_by(
                SleepSessionRevision.start_time_utc,
                SleepSessionRevision.end_time_utc,
                SleepSessionRevision.id,
            )
        )
    )
    grouped: dict[tuple[datetime, datetime], list[SleepSessionRevision]] = {}
    for row in rows:
        grouped.setdefault((row.start_time_utc, row.end_time_utc), []).append(row)
    selections: list[CanonicalSleepSelection] = []
    for key in sorted(grouped):
        revisions = grouped[key]
        chosen = min(revisions, key=_sleep_revision_sort_key)
        if chosen.end_local_date != local_day:
            continue
        lineage = _canonical_input_lineage(
            (
                revision.provenance.value,
                str(revision.raw_contribution_id) if revision.raw_contribution_id else None,
            )
            for revision in revisions
        )
        conflict = len({revision.semantic_digest for revision in revisions}) > 1 or any(
            revision.quality_flags & QUALITY_CONFLICT for revision in revisions
        )
        selections.append(
            CanonicalSleepSelection(
                session=chosen,
                contributing_revision_ids=tuple(sorted(revision.id for revision in revisions)),
                input_lineage=lineage,
                conflict=conflict,
            )
        )
    return selections


def _sleep_revision_sort_key(revision: SleepSessionRevision) -> tuple[str, str, str, str]:
    return (
        revision.semantic_digest,
        revision.provenance.value,
        str(revision.raw_contribution_id or ""),
        str(revision.id),
    )


def _rebuild_sleep_summary(db: OrmSession, participant_id: uuid.UUID, local_day: date) -> None:
    selections = select_current_sleep_sessions(db, participant_id, local_day)
    if not selections:
        _remove_current_daily_summary(db, participant_id, MetricName.SLEEP, local_day)
        return
    durations = [_sleep_minutes(selection.session) for selection in selections]
    value_decimal = (
        _decimal_minutes(sum(durations, Decimal(0)))
        if all(duration is not None for duration in durations)
        else None
    )
    input_lineage = _canonical_input_lineage(
        input_item for selection in selections for input_item in selection.input_lineage
    )
    _replace_daily_summary(
        db,
        participant_id,
        MetricName.SLEEP,
        local_day,
        value_integer=None,
        value_decimal=value_decimal,
        observed_count=len(selections),
        raw_observation_count=None,
        conflict_count=sum(selection.conflict for selection in selections),
        provenance=_provenance_from_input_lineage(input_lineage, fallback=ProvenanceKind.UPLOAD),
        input_lineage=input_lineage,
        partition_id=None,
    )


def _sleep_minutes(session: SleepSessionRevision) -> Decimal | None:
    """Prefer a source summary, otherwise derive only complete known sleep stages."""

    summary = session.summary
    if type(summary) is dict and type(summary.get("asleep_minutes")) is int:
        asleep_minutes = summary["asleep_minutes"]
        if 0 <= asleep_minutes <= INT64_MAX:
            return Decimal(asleep_minutes)
    if (
        not session.processed
        or session.stages_status != SleepStagesStatus.AVAILABLE
        or not session.stages
    ):
        return None
    stages = sorted(session.stages, key=lambda stage: (stage.position, stage.start_time_utc))
    if (
        stages[0].start_time_utc != session.start_time_utc
        or stages[-1].end_time_utc != session.end_time_utc
    ):
        return None
    expected_start = session.start_time_utc
    for stage in stages:
        if stage.start_time_utc != expected_start or stage.end_time_utc <= stage.start_time_utc:
            return None
        expected_start = stage.end_time_utc
    if session.sleep_type == SleepType.STAGES:
        asleep_types = {"light", "rem", "deep"}
        allowed_types = asleep_types | {"awake"}
    else:
        asleep_types = {"asleep"}
        allowed_types = asleep_types | {"awake", "restless"}
    if any(stage.stage_type not in allowed_types for stage in stages):
        return None
    microseconds = sum(
        _duration_microseconds(stage.end_time_utc - stage.start_time_utc)
        for stage in stages
        if stage.stage_type in asleep_types
    )
    return _decimal_minutes(Decimal(microseconds) / Decimal(60_000_000))


def _duration_microseconds(value: timedelta) -> int:
    return value.days * 86_400_000_000 + value.seconds * 1_000_000 + value.microseconds


def _decimal_minutes(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _replace_daily_summary(
    db: OrmSession,
    participant_id: uuid.UUID,
    metric: MetricName,
    local_day: date,
    *,
    value_integer: int | None,
    value_decimal: Decimal | None,
    observed_count: int | None,
    raw_observation_count: int | None,
    conflict_count: int,
    provenance: ProvenanceKind,
    input_lineage: InputLineage,
    partition_id: uuid.UUID | None,
) -> DailySummaryRevision:
    pointer = db.scalar(
        select(CurrentDailySummary)
        .where(
            CurrentDailySummary.participant_id == participant_id,
            CurrentDailySummary.metric == metric,
            CurrentDailySummary.local_date == local_day,
        )
        .with_for_update()
    )
    revision = (
        db.scalar(
            select(func.max(DailySummaryRevision.revision)).where(
                DailySummaryRevision.participant_id == participant_id,
                DailySummaryRevision.metric == metric,
                DailySummaryRevision.local_date == local_day,
            )
        )
        or 0
    ) + 1
    summary = DailySummaryRevision(
        participant_id=participant_id,
        metric=metric,
        local_date=local_day,
        revision=revision,
        value_integer=value_integer,
        value_decimal=value_decimal,
        observed_count=observed_count,
        raw_observation_count=raw_observation_count,
        conflict_count=conflict_count,
        provenance=provenance,
        input_lineage=_input_lineage_metadata(input_lineage),
        partition_id=partition_id,
    )
    db.add(summary)
    db.flush()
    if pointer is None:
        db.add(
            CurrentDailySummary(
                participant_id=participant_id,
                metric=metric,
                local_date=local_day,
                summary_revision_id=summary.id,
            )
        )
    else:
        pointer.summary_revision_id = summary.id
    return summary


def _remove_current_daily_summary(
    db: OrmSession, participant_id: uuid.UUID, metric: MetricName, local_day: date
) -> None:
    pointer = db.scalar(
        select(CurrentDailySummary)
        .where(
            CurrentDailySummary.participant_id == participant_id,
            CurrentDailySummary.metric == metric,
            CurrentDailySummary.local_date == local_day,
        )
        .with_for_update()
    )
    if pointer is not None:
        db.delete(pointer)


def _next_partition_revision(
    db: OrmSession, participant_id: uuid.UUID, metric: PartitionMetric, local_day: date
) -> int:
    return (
        db.scalar(
            select(func.max(DatasetPartition.revision)).where(
                DatasetPartition.participant_id == participant_id,
                DatasetPartition.metric == metric,
                DatasetPartition.local_date == local_day,
            )
        )
        or 0
    ) + 1


def _next_sleep_revision(
    db: OrmSession, participant_id: uuid.UUID, source_origin: str, source_key: str
) -> int:
    return (
        db.scalar(
            select(func.max(SleepSessionRevision.revision)).where(
                SleepSessionRevision.participant_id == participant_id,
                SleepSessionRevision.source_origin == source_origin,
                SleepSessionRevision.source_key == source_key,
            )
        )
        or 0
    ) + 1


def _load_identities_for_partitions(
    db: OrmSession,
    participant_id: uuid.UUID,
    metric: PartitionMetric,
    partition_ids: set[uuid.UUID],
) -> dict[tuple[str, str], CurrentObservationIdentity]:
    if not partition_ids:
        return {}
    return {
        (identity.source_origin, identity.source_key): identity
        for identity in db.scalars(
            select(CurrentObservationIdentity)
            .where(
                CurrentObservationIdentity.participant_id == participant_id,
                CurrentObservationIdentity.metric == metric,
                CurrentObservationIdentity.partition_id.in_(partition_ids),
            )
            .with_for_update()
        )
    }


def _refresh_current_identities(
    db: OrmSession,
    participant_id: uuid.UUID,
    metric: PartitionMetric,
    reconciled: dict[date, list[StepInterval] | list[HeartRateSample]],
    existing: dict[tuple[str, str], CurrentObservationIdentity],
    published_by_date: dict[date, DatasetPartition],
    current_pointers: dict[date, CurrentDatasetPartition],
) -> None:
    final = {
        (row.source_origin, row.source_key): row for rows in reconciled.values() for row in rows
    }
    for key, identity in existing.items():
        row = final.get(key)
        if row is None:
            db.delete(identity)
            continue
        partition = published_by_date.get(row.local_date)
        if partition is None:
            pointer = current_pointers.get(row.local_date)
            partition_id = pointer.partition_id if pointer is not None else None
        else:
            partition_id = partition.id
        identity.source_revision = row.source_revision
        identity.semantic_digest = _measurement_digest(row)
        identity.local_date = row.local_date
        identity.partition_id = partition_id
    existing_keys = set(existing)
    for key, row in final.items():
        if key in existing_keys:
            continue
        partition = published_by_date.get(row.local_date)
        if partition is None:
            pointer = current_pointers.get(row.local_date)
            partition_id = pointer.partition_id if pointer is not None else None
        else:
            partition_id = partition.id
        db.add(
            CurrentObservationIdentity(
                participant_id=participant_id,
                metric=metric,
                source_origin=row.source_origin,
                source_key=row.source_key,
                source_revision=row.source_revision,
                semantic_digest=_measurement_digest(row),
                local_date=row.local_date,
                partition_id=partition_id,
            )
        )


def _refresh_identity_revisions_without_partition_changes(
    db: OrmSession,
    identities: dict[tuple[str, str], CurrentObservationIdentity],
    incoming: Sequence[StepInterval] | Sequence[HeartRateSample],
) -> None:
    for row in incoming:
        identity = identities.get((row.source_origin, row.source_key))
        if identity is not None and row.source_revision > identity.source_revision:
            identity.source_revision = row.source_revision


def _measurement_digest(row: StepInterval | HeartRateSample) -> str:
    if isinstance(row, StepInterval):
        payload = {
            "kind": "steps",
            "start": row.start_time_utc.isoformat(),
            "end": row.end_time_utc.isoformat(),
            "start_offset": row.start_offset_seconds,
            "end_offset": row.end_offset_seconds,
            "local_date": row.local_date.isoformat(),
            "count": row.count,
        }
    else:
        payload = {
            "kind": "heart_rate",
            "time": row.sample_time_utc.isoformat(),
            "offset": row.offset_seconds,
            "local_date": row.local_date.isoformat(),
            "bpm": row.beats_per_minute,
        }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _sleep_digest(session: SleepSession) -> str:
    """Digest physical sleep semantics, excluding source-local clock presentation.

    Original offsets and local dates remain on every immutable source revision.
    They cannot make two otherwise identical UTC sessions count twice when two
    sources report the same sleep in different local-clock representations.
    """

    payload = {
        "start": session.start_time_utc.isoformat(),
        "end": session.end_time_utc.isoformat(),
        "type": session.sleep_type,
        "processed": session.processed,
        "stages_status": session.stages_status,
        "summary": session.summary,
        "stages": [
            {
                "start": stage.start_time_utc.isoformat(),
                "end": stage.end_time_utc.isoformat(),
                "type": stage.stage_type,
            }
            for stage in session.stages
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _row_sequence_digest(
    metric: PartitionMetric,
    rows: Iterable[StepInterval] | Iterable[HeartRateSample],
) -> tuple[str, ...]:
    return tuple(
        f"{_measurement_digest(row)}:{row.source_origin}:{row.source_key}:{row.source_revision}:"
        f"{row.quality_flags}:{','.join(row.lineage)}:{_canonical_input_lineage(row.input_lineage)}"
        for row in sorted(rows, key=_row_sort_key)
    )


def _row_sort_key(row: StepInterval | HeartRateSample) -> tuple:
    if isinstance(row, StepInterval):
        return (
            row.start_time_utc,
            row.end_time_utc,
            row.count,
            row.source_origin,
            row.source_key,
            row.source_revision,
        )
    return (
        row.sample_time_utc,
        row.beats_per_minute,
        row.offset_seconds,
        row.source_origin,
        row.source_key,
        row.source_revision,
    )


def _deterministic_winner(
    first: StepInterval | HeartRateSample, second: StepInterval | HeartRateSample
) -> tuple[StepInterval | HeartRateSample, StepInterval | HeartRateSample]:
    # Measurement digest decides conflicts before an archive-controlled source label can tie-break.
    first_key = (
        _measurement_digest(first),
        _input_lineage_sequence_key(first.input_lineage),
        first.source_origin,
        first.source_key,
    )
    second_key = (
        _measurement_digest(second),
        _input_lineage_sequence_key(second.input_lineage),
        second.source_origin,
        second.source_key,
    )
    return (first, second) if first_key <= second_key else (second, first)


def _source_reference(row: StepInterval | HeartRateSample) -> str:
    return f"{row.source_origin}:{row.source_key}"


def _with_lineage(
    row: StepInterval | HeartRateSample,
    additional: str,
    *,
    conflict: bool,
    additional_input_lineage: InputLineage = (),
) -> StepInterval | HeartRateSample:
    lineage = tuple(sorted({*row.lineage, _source_reference(row), additional}))
    quality_flags = row.quality_flags | (QUALITY_CONFLICT if conflict else 0)
    return replace(
        row,
        lineage=lineage,
        input_lineage=_canonical_input_lineage((*row.input_lineage, *additional_input_lineage)),
        quality_flags=quality_flags,
    )


def _canonical_input_lineage(entries: Iterable[tuple[str, str | None]]) -> InputLineage:
    return tuple(sorted(set(entries), key=_input_lineage_sort_key))


def _input_lineage_sort_key(entry: tuple[str, str | None]) -> tuple[str, str]:
    return (entry[0], entry[1] or "")


def _input_lineage_sequence_key(input_lineage: InputLineage) -> tuple[tuple[str, str], ...]:
    return tuple(_input_lineage_sort_key(entry) for entry in input_lineage)


def _input_lineage_from_rows(
    rows: Sequence[StepInterval] | Sequence[HeartRateSample],
) -> InputLineage:
    return _canonical_input_lineage(input_item for row in rows for input_item in row.input_lineage)


def _input_lineage_metadata(input_lineage: InputLineage) -> list[dict[str, str | None]]:
    return [
        {"provenance": provenance, "raw_contribution_id": raw_contribution_id}
        for provenance, raw_contribution_id in input_lineage
    ]


def _provenance_from_input_lineage(
    input_lineage: InputLineage, *, fallback: ProvenanceKind
) -> ProvenanceKind:
    source_types = {provenance for provenance, _ in input_lineage}
    if not source_types:
        return fallback
    if len(source_types) > 1:
        return ProvenanceKind.MIXED
    try:
        return ProvenanceKind(source_types.pop())
    except ValueError as error:
        raise PublicationValidationError("observation has unsupported input provenance") from error


def _single_raw_contribution_id(input_lineage: InputLineage) -> uuid.UUID | None:
    raw_ids = {
        raw_contribution_id for _, raw_contribution_id in input_lineage if raw_contribution_id
    }
    if len(raw_ids) != 1:
        return None
    try:
        return uuid.UUID(raw_ids.pop())
    except ValueError as error:
        raise PublicationValidationError(
            "observation has malformed raw contribution lineage"
        ) from error


def _nearby_dates(dates: set[date]) -> set[date]:
    # Accepted step intervals are capped at 36 hours and original offsets at
    # +/-18 hours.  Three adjacent local dates on either side conservatively
    # covers every physically overlapping interval without a history-wide scan.
    return {
        local_day + timedelta(days=delta) for local_day in dates for delta in (-3, -2, -1, 1, 2, 3)
    }


def _chunks(values: Sequence[tuple[str, str]], size: int) -> Iterable[list[tuple[str, str]]]:
    iterator = iter(values)
    while batch := list(islice(iterator, size)):
        yield batch
