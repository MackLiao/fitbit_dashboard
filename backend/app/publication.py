"""Atomic current-dataset publication from fully normalized contributions.

This module is deliberately independent of HTTP and providers.  Upload workers,
mock sync, and later demo/raw seeding all use the same publication entry points.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import islice

from sqlalchemy import and_, func, or_, select, tuple_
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
    RawContribution,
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
    SleepStage,
    StepInterval,
)
from app.source_index import (
    SourceIndexError,
    load_candidate_identities,
    load_heart_rate_day_identities,
    persist_source_candidates,
    read_current_source_rows,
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
class SourceLineageMetadata:
    """Identity-safe immutable source references and their content classification."""

    entries: tuple[dict[str, str | bool], ...]
    synthetic_status: str


@dataclass(frozen=True)
class CanonicalSleepSelection:
    """One current physical sleep session after cross-source equivalence resolution."""

    session: SleepSessionRevision
    contributing_revision_ids: tuple[uuid.UUID, ...]
    input_lineage: InputLineage
    conflict: bool


@dataclass(frozen=True)
class CanonicalSleepIndex:
    """Canonical sleep metadata for availability queries without loading stages."""

    participant_id: uuid.UUID
    session_revision_id: uuid.UUID
    end_local_date: date
    provenance: ProvenanceKind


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


@dataclass(frozen=True)
class SourceSnapshot:
    generation: uuid.UUID
    windows: tuple[tuple[datetime, datetime], ...]
    metrics: frozenset[str]


def publish_contribution(
    db: OrmSession,
    storage: PrivateStorage,
    claim: ClaimedJob,
    contribution: NormalizedContribution,
    *,
    provenance: ProvenanceKind,
    snapshot: SourceSnapshot | None = None,
) -> PublicationReport:
    """Publish all current partition, summary, and sleep changes in one transaction.

    Files are immutable and may be staged before commit.  If validation or fresh
    authorization fails, no current pointer changes are flushed/committed.
    """

    job = verify_claim(db, claim)
    participant = assert_collection_authorized(
        db, job.participant_id, real=provenance == ProvenanceKind.GOOGLE_HEALTH
    )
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
    contribution = _tag_contribution_input(
        db,
        contribution,
        provenance,
        job,
        connection,
    )

    replaced = {"steps": set(), "heart_rate": set(), "sleep": set()}
    if provenance == ProvenanceKind.GOOGLE_HEALTH:
        if snapshot is None or connection is None or snapshot.generation != connection.generation:
            raise PublicationAuthorizationError("Google connection changed during collection.")
        replaced = _replace_source_snapshot(db, participant.id, connection, contribution, snapshot)
    elif snapshot is not None:
        raise PublicationValidationError("Only Google collection can replace source windows.")

    published_partitions, deduplicated = _publish_metric(
        db,
        storage,
        participant.id,
        job,
        PartitionMetric.STEPS,
        contribution.steps,
        provenance,
        replaced_dates=replaced["steps"],
    )
    heart_rate_partitions, heart_rate_deduplicated = _publish_metric(
        db,
        storage,
        participant.id,
        job,
        PartitionMetric.HEART_RATE,
        contribution.heart_rate,
        provenance,
        replaced_dates=replaced["heart_rate"],
    )
    published_sleep_sessions = _publish_sleep_sessions(
        db,
        participant.id,
        job,
        contribution.sleep_sessions,
        provenance,
    )
    for day in sorted(replaced["sleep"]):
        _rebuild_sleep_summary(db, participant.id, day)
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


def _replace_source_snapshot(db, participant_id, connection, contribution, snapshot):
    """Remove only this source's complete physical windows and moved logical keys.

    Immutable source files, partitions and sleep revisions remain available for
    export lineage. Unrequested metrics and other source namespaces are untouched.
    """
    if (
        not snapshot.windows
        or len(snapshot.windows) > 2
        or not snapshot.metrics <= {"steps", "heart_rate", "sleep"}
    ):
        raise PublicationValidationError("Invalid Google snapshot scope.")
    for start, end in snapshot.windows:
        if start.tzinfo is None or end.tzinfo is None or end - start != timedelta(days=1):
            raise PublicationValidationError("Invalid Google snapshot window.")
    origin = f"sync:{connection.provider.value}:{connection.id}"
    dates = {"steps": set(), "heart_rate": set(), "sleep": set()}
    for metric, incoming in (
        ("steps", contribution.steps),
        ("heart_rate", contribution.heart_rate),
        ("sleep", contribution.sleep_sessions),
    ):
        if metric not in snapshot.metrics:
            if incoming:
                raise PublicationValidationError("Google returned an ungranted measurement.")
            continue
        field = {
            "steps": "start_time_utc",
            "heart_rate": "sample_time_utc",
            "sleep": "end_time_utc",
        }[metric]
        for row in incoming:
            if not any(start <= getattr(row, field) < end for start, end in snapshot.windows):
                raise PublicationValidationError(
                    "Google returned a record outside its requested window."
                )
        model = CurrentSleepSession if metric == "sleep" else CurrentObservationIdentity
        instant = getattr(SleepSessionRevision if metric == "sleep" else model, field)
        base = select(model).where(
            model.participant_id == participant_id, model.source_origin == origin
        )
        if metric == "sleep":
            base = base.join(
                SleepSessionRevision, SleepSessionRevision.id == model.session_revision_id
            )
        else:
            base = base.where(model.metric == PartitionMetric(metric))
        by_id = {}
        conditions = [
            or_(*(and_(instant >= start, instant < end) for start, end in snapshot.windows))
        ]
        keys = sorted({row.source_key for row in incoming})
        conditions.extend(model.source_key.in_(keys[i : i + 500]) for i in range(0, len(keys), 500))
        for condition in conditions:
            rows = list(db.scalars(base.where(condition).limit(200001)))
            for row in rows:
                by_id[row.id] = row
            if len(by_id) > 200000:
                raise PublicationValidationError(
                    "Google replacement window exceeds publication limits."
                )
        if metric == "sleep":
            revisions = [
                db.get(SleepSessionRevision, row.session_revision_id) for row in by_id.values()
            ]
            intervals = {(row.start_time_utc, row.end_time_utc) for row in revisions}
            dates[metric].update(row.end_local_date for row in revisions)
            dates[metric].update(
                row.end_local_date
                for _, row in _load_exact_current_sleep_peers(
                    db, participant_id, intervals
                ).values()
            )
        else:
            dates[metric].update(row.local_date for row in by_id.values())
        for row in by_id.values():
            db.delete(row)
        db.flush()
    return dates


def _tag_contribution_input(
    db: OrmSession,
    contribution: NormalizedContribution,
    provenance: ProvenanceKind,
    job: IngestionJob,
    connection: SourceConnection | None,
) -> NormalizedContribution:
    """Attach server-derived lineage and a qualified logical source namespace.

    Archive labels and row origins are untrusted and must never share the same
    replacement namespace as a connected provider merely because their text is
    equal.  Upload namespaces remain stable across later archives from the same
    declared source so source revisions still replace their own observations.
    """

    input_item: InputLineage = (
        (provenance.value, str(job.raw_contribution_id) if job.raw_contribution_id else None),
    )

    if connection is not None:
        namespace = f"sync:{connection.provider.value}:{connection.id}"

        def qualified_origin(_: str) -> str:
            return namespace

    else:
        if job.raw_contribution_id is None:
            raise PublicationValidationError("upload publication has no raw contribution")
        raw = db.scalar(
            select(RawContribution)
            .execution_options(populate_existing=True)
            .where(RawContribution.id == job.raw_contribution_id)
            .with_for_update()
        )
        if raw is None or raw.participant_id != job.participant_id:
            raise PublicationValidationError("upload raw contribution is unavailable")
        if raw.is_synthetic is None:
            raise PublicationValidationError(
                "upload raw contribution has no verified content classification"
            )

        def qualified_origin(declared_origin: str) -> str:
            digest = hashlib.sha256(
                f"{contribution.source_label}\x00{declared_origin}".encode()
            ).hexdigest()
            return f"upload:{digest}"

    def tag(row: StepInterval | HeartRateSample | SleepSession):
        return replace(
            row,
            source_origin=qualified_origin(row.source_origin),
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


def assert_collection_authorized(
    db: OrmSession, participant_id: uuid.UUID, *, real: bool = False
) -> Participant:
    """Lock fresh account/enrollment rows and require one collection-eligible study."""

    from app.access import real_consent_matches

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
            if (real or study.consent_version) and not real_consent_matches(study, consent):
                continue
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
    *,
    replaced_dates: set[date] | None = None,
) -> tuple[int, int]:
    if not incoming and not replaced_dates:
        return 0, 0
    _validate_metric_rows(metric, _group_metric_rows(incoming))
    direct_identities = _load_identities(db, participant_id, metric, incoming)
    try:
        existing_source_rows = {
            (row.source_origin, row.source_key): row
            for row in read_current_source_rows(
                db,
                storage,
                metric=metric,
                identities=list(direct_identities.values()),
                measurement_digest=_measurement_digest,
            )
        }
    except SourceIndexError as error:
        raise PublicationValidationError(str(error)) from error
    accepted, deduplicated = _select_metric_candidates(
        incoming,
        direct_identities,
        existing_source_rows,
    )
    seed_dates = {row.local_date for row in incoming} | (replaced_dates or set())
    # Capture an old source date before persist_source_candidates moves its
    # identity.  A replacement can make an unchanged peer visible there.
    seed_dates.update(identity.local_date for identity in direct_identities.values())

    try:
        persist_source_candidates(
            db,
            storage,
            participant_id=participant_id,
            metric=metric,
            provenance=provenance,
            raw_contribution_id=job.raw_contribution_id,
            candidates=accepted,
            identities=direct_identities,
            measurement_digest=_measurement_digest,
        )
        seed_dates.update(row.local_date for row in accepted)
        write_dates, context_dates = _reconciliation_dates(seed_dates)
        if metric == PartitionMetric.HEART_RATE and provenance == ProvenanceKind.GOOGLE_HEALTH:
            published, canonical_deduplicated = _publish_heart_rate_days(
                db, storage, participant_id, write_dates, provenance
            )
            return published, deduplicated + canonical_deduplicated
        identities = load_candidate_identities(
            db,
            participant_id=participant_id,
            metric=metric,
            candidate_dates=context_dates,
        )
        source_rows = read_current_source_rows(
            db,
            storage,
            metric=metric,
            identities=identities,
            measurement_digest=_measurement_digest,
        )
    except SourceIndexError as error:
        raise PublicationValidationError(str(error)) from error
    reconciled, canonical_deduplicated = _canonicalize_metric(metric, source_rows)
    published = _write_metric_partitions(
        db,
        storage,
        participant_id,
        metric,
        identities,
        reconciled,
        write_dates,
        context_dates,
        provenance,
    )
    return published, deduplicated + canonical_deduplicated


def _publish_heart_rate_days(db, storage, participant_id, write_dates, provenance):
    published = 0
    deduplicated = 0
    for local_day in sorted(write_dates):
        identities = load_heart_rate_day_identities(
            db, participant_id=participant_id, local_day=local_day
        )
        rows = read_current_source_rows(
            db,
            storage,
            metric=PartitionMetric.HEART_RATE,
            identities=identities,
            measurement_digest=_measurement_digest,
        )
        reconciled, _ = _canonicalize_metric(PartitionMetric.HEART_RATE, rows)
        counts = Counter(row.sample_time_utc for row in rows)
        deduplicated += sum(
            counts[row.sample_time_utc] - 1 for row in reconciled.get(local_day, ())
        )
        published += _write_metric_partitions(
            db,
            storage,
            participant_id,
            PartitionMetric.HEART_RATE,
            identities,
            reconciled,
            {local_day},
            set(reconciled) | {local_day},
            provenance,
        )
    return published, deduplicated


def _write_metric_partitions(
    db,
    storage,
    participant_id,
    metric,
    identities,
    reconciled,
    write_dates,
    context_dates,
    provenance,
):
    _validate_metric_rows(metric, reconciled)
    current_pointers = _load_current_pointers(db, participant_id, metric, write_dates)
    context_pointers = _load_current_pointers(
        db,
        participant_id,
        metric,
        context_dates - write_dates,
        lock=False,
    )
    original_rows = _read_current_rows(db, storage, metric, current_pointers)
    changed_dates = {
        local_day
        for local_day in write_dates
        if _row_sequence_digest(metric, original_rows.get(local_day, ()))
        != _row_sequence_digest(metric, reconciled.get(local_day, ()))
    }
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
    _link_current_source_identities(
        identities,
        reconciled,
        published_by_date,
        {**context_pointers, **current_pointers},
        write_dates,
    )
    return len(published_by_date)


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
    *,
    lock: bool = True,
) -> dict[date, CurrentDatasetPartition]:
    if not candidate_dates:
        return {}
    statement = (
        select(CurrentDatasetPartition)
        .execution_options(populate_existing=True)
        .where(
            CurrentDatasetPartition.participant_id == participant_id,
            CurrentDatasetPartition.metric == metric,
            CurrentDatasetPartition.local_date.in_(sorted(candidate_dates)),
        )
    )
    if lock:
        statement = statement.with_for_update()
    return {pointer.local_date: pointer for pointer in db.scalars(statement)}


def _read_current_rows(
    db: OrmSession,
    storage: PrivateStorage,
    metric: PartitionMetric,
    pointers: dict[date, CurrentDatasetPartition],
) -> dict[date, list[StepInterval] | list[HeartRateSample]]:
    rows: dict[date, list[StepInterval] | list[HeartRateSample]] = {}
    for local_day, pointer in pointers.items():
        partition = db.scalar(
            select(DatasetPartition)
            .execution_options(populate_existing=True)
            .where(DatasetPartition.id == pointer.partition_id)
        )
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


def _select_metric_candidates(
    incoming: Sequence[StepInterval] | Sequence[HeartRateSample],
    existing: dict[tuple[str, str], CurrentObservationIdentity],
    existing_source_rows: dict[tuple[str, str], StepInterval | HeartRateSample],
) -> tuple[list[StepInterval] | list[HeartRateSample], int]:
    """Select one authoritative input version per logical source key.

    Cross-source choices happen only after this step.  A source's losing display
    candidate still receives a private snapshot/index row below, so it can be
    revealed when another source later revises away.
    """

    selected: dict[tuple[str, str], StepInterval | HeartRateSample] = {}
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
        prior = selected.get(key)
        if prior is None:
            selected[key] = candidate
            continue
        if candidate.source_revision > prior.source_revision:
            selected[key] = candidate
            deduplicated += 1
            continue
        if candidate.source_revision < prior.source_revision:
            deduplicated += 1
            continue
        if _measurement_digest(candidate) == _measurement_digest(prior):
            deduplicated += 1
            continue
        winner, loser = _deterministic_winner(prior, candidate)
        selected[key] = _with_lineage(
            winner,
            _source_reference(loser),
            conflict=True,
            additional_lineage=loser.lineage,
            additional_input_lineage=loser.input_lineage,
            additional_quality_flags=loser.quality_flags,
        )
        deduplicated += 1

    accepted: list[StepInterval | HeartRateSample] = []
    for key, candidate in selected.items():
        identity = existing.get(key)
        if identity is None or candidate.source_revision > identity.source_revision:
            accepted.append(candidate)
            continue
        if candidate.source_revision < identity.source_revision:
            deduplicated += 1
            continue
        candidate_digest = _measurement_digest(candidate)
        if candidate_digest == identity.semantic_digest:
            if candidate.quality_flags & QUALITY_CONFLICT:
                existing_row = existing_source_rows.get(key)
                if existing_row is None:
                    raise PublicationValidationError(
                        "current source metadata is missing its snapshot payload; "
                        "re-import the data"
                    )
                accepted.append(
                    _with_lineage(
                        existing_row,
                        _source_reference(candidate),
                        conflict=True,
                        additional_lineage=candidate.lineage,
                        additional_input_lineage=candidate.input_lineage,
                        additional_quality_flags=candidate.quality_flags,
                    )
                )
                continue
            deduplicated += 1
            continue
        existing_row = existing_source_rows.get(key)
        if existing_row is None:
            raise PublicationValidationError(
                "current source metadata is missing its snapshot payload; re-import the data"
            )
        winner, loser = _deterministic_winner(existing_row, candidate)
        accepted.append(
            _with_lineage(
                winner,
                _source_reference(loser),
                conflict=True,
                additional_lineage=loser.lineage,
                additional_input_lineage=loser.input_lineage,
                additional_quality_flags=loser.quality_flags,
            )
        )
        deduplicated += 1
    return accepted, deduplicated


def _canonicalize_metric(
    metric: PartitionMetric,
    source_rows: Sequence[StepInterval] | Sequence[HeartRateSample],
) -> tuple[dict[date, list[StepInterval] | list[HeartRateSample]], int]:
    """Resolve canonical display rows from all current source candidates in scope."""

    if metric == PartitionMetric.STEPS:
        resolved, deduplicated = _resolve_step_overlaps(list(source_rows))
    else:
        resolved, deduplicated = _resolve_heart_rate_collisions(list(source_rows))
    final: dict[date, list[StepInterval] | list[HeartRateSample]] = {}
    for row in resolved:
        final.setdefault(row.local_date, []).append(row)
    for values in final.values():
        values.sort(key=_row_sort_key)
    return final, deduplicated


def _group_metric_rows(
    rows: Sequence[StepInterval] | Sequence[HeartRateSample],
) -> dict[date, list[StepInterval] | list[HeartRateSample]]:
    grouped: dict[date, list[StepInterval] | list[HeartRateSample]] = {}
    for row in rows:
        grouped.setdefault(row.local_date, []).append(row)
    return grouped


def _link_current_source_identities(
    identities: Sequence[CurrentObservationIdentity],
    reconciled: dict[date, list[StepInterval] | list[HeartRateSample]],
    published_by_date: dict[date, DatasetPartition],
    current_pointers: dict[date, CurrentDatasetPartition],
    write_dates: set[date],
) -> None:
    """Update source links for canonical groups that touch the write window.

    Read-context dates are deliberately not promoted to writes.  Their existing
    links must survive an unrelated publication that merely needs them to avoid
    resurrecting a suppressed peer at the edge of the write window.
    """

    partitions_by_date = {
        local_day: partition.id for local_day, partition in published_by_date.items()
    }
    partitions_by_date.update(
        {
            local_day: pointer.partition_id
            for local_day, pointer in current_pointers.items()
            if local_day not in partitions_by_date
        }
    )
    canonical_partitions: dict[str, uuid.UUID] = {}
    identity_dates = {
        f"{identity.source_origin}:{identity.source_key}": identity.local_date
        for identity in identities
    }
    for local_day, rows in reconciled.items():
        partition_id = partitions_by_date.get(local_day)
        if partition_id is None:
            continue
        for row in rows:
            source_references = {_source_reference(row), *row.lineage}
            if not any(
                identity_dates.get(source_reference) in write_dates
                for source_reference in source_references
            ):
                continue
            for source_reference in source_references:
                canonical_partitions[source_reference] = partition_id
    for identity in identities:
        partition_id = canonical_partitions.get(f"{identity.source_origin}:{identity.source_key}")
        if partition_id is not None:
            identity.partition_id = partition_id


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
                additional_lineage=loser.lineage,
                additional_input_lineage=loser.input_lineage,
                additional_quality_flags=loser.quality_flags,
            )
            deduplicated += 1
            continue
        if same_interval:
            winner, loser = _deterministic_winner(existing, candidate)
            resolved[index] = _with_lineage(
                winner,
                _source_reference(loser),
                conflict=True,
                additional_lineage=loser.lineage,
                additional_input_lineage=loser.input_lineage,
                additional_quality_flags=loser.quality_flags,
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
            additional_lineage=loser.lineage,
            additional_input_lineage=loser.input_lineage,
            additional_quality_flags=loser.quality_flags,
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
    start_utc = _utc_instant(start)
    end_utc = _utc_instant(end)
    if end_utc <= start_utc:
        raise PublicationValidationError(f"{label} end_time must be after start_time")
    if end_utc - start_utc > MAX_INTERVAL_DURATION:
        raise PublicationValidationError(f"{label} interval exceeds the supported 36-hour duration")
    if type(start_offset) is not int or type(end_offset) is not int:
        raise PublicationValidationError(f"{label} offsets must be whole seconds")
    if not -64_800 <= start_offset <= 64_800 or not -64_800 <= end_offset <= 64_800:
        raise PublicationValidationError(f"{label} offsets are outside supported bounds")
    if expected_local_date != _local_date(start, start_offset):
        raise PublicationValidationError(f"{label} local date does not match its original offset")


def _local_date(instant: datetime, offset_seconds: int) -> date:
    return (_utc_instant(instant) + timedelta(seconds=offset_seconds)).date()


def _utc_instant(instant: datetime) -> datetime:
    """Normalize an aware model timestamp before physical-time comparisons."""

    return instant.astimezone(UTC)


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
            if candidate.source_revision == existing.source_revision:
                if (
                    candidate_digest == existing.semantic_digest
                    and not candidate.quality_flags & QUALITY_CONFLICT
                ):
                    continue
                existing_candidate = _sleep_session_from_revision(existing)
                if candidate_digest == existing.semantic_digest:
                    candidate = _with_sleep_conflict_lineage(existing_candidate, candidate)
                else:
                    winner, loser = _deterministic_sleep_winner(existing_candidate, candidate)
                    candidate = _with_sleep_conflict_lineage(winner, loser)
        accepted.append((candidate, pointer, existing))

    # A replacement may move a source session far away.  Load exact peers of
    # both its old and new physical intervals so every local date whose
    # canonical choice can change receives an atomically rebuilt summary.
    exact_intervals = {
        (candidate.start_time_utc, candidate.end_time_utc) for candidate, _, _ in accepted
    }
    exact_intervals.update(
        (existing.start_time_utc, existing.end_time_utc)
        for _, _, existing in accepted
        if existing is not None
    )
    current.update(_load_exact_current_sleep_peers(db, participant_id, exact_intervals))
    _validate_sleep_overlaps(current, accepted)
    published = 0
    for candidate, pointer, existing in accepted:
        candidate_digest = _sleep_digest(candidate)
        input_lineage = _canonical_input_lineage(candidate.input_lineage)
        session_provenance = _provenance_from_input_lineage(input_lineage, fallback=provenance)
        exact_intervals_for_candidate = {
            (candidate.start_time_utc, candidate.end_time_utc),
        }
        if existing is not None:
            affected_days.add(existing.end_local_date)
            exact_intervals_for_candidate.add((existing.start_time_utc, existing.end_time_utc))
        affected_days.update(
            revision.end_local_date
            for _, revision in current.values()
            if (revision.start_time_utc, revision.end_time_utc) in exact_intervals_for_candidate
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
            provenance=session_provenance,
            raw_contribution_id=_single_raw_contribution_id(input_lineage),
            input_lineage=_input_lineage_metadata(input_lineage),
            quality_flags=candidate.quality_flags,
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
        if candidate.source_revision < existing.source_revision:
            continue
        if _sleep_digest(candidate) == _sleep_digest(existing):
            continue
        winner, loser = _deterministic_sleep_winner(existing, candidate)
        selected[key] = _with_sleep_conflict_lineage(winner, loser)
    return sorted(
        selected.values(),
        key=lambda item: (
            item.source_origin,
            item.source_key,
            item.source_revision,
            _sleep_digest(item),
        ),
    )


def _sleep_session_from_revision(revision: SleepSessionRevision) -> SleepSession:
    """Materialize an immutable current revision for a conflict metadata successor."""

    return SleepSession(
        start_time_utc=revision.start_time_utc,
        end_time_utc=revision.end_time_utc,
        start_offset_seconds=revision.start_offset_seconds,
        end_offset_seconds=revision.end_offset_seconds,
        end_local_date=revision.end_local_date,
        sleep_type=revision.sleep_type.value,
        processed=revision.processed,
        stages_status=revision.stages_status.value,
        source_key=revision.source_key,
        source_revision=revision.source_revision,
        source_origin=revision.source_origin,
        stages=tuple(
            SleepStage(
                start_time_utc=stage.start_time_utc,
                end_time_utc=stage.end_time_utc,
                start_offset_seconds=stage.start_offset_seconds,
                end_offset_seconds=stage.end_offset_seconds,
                stage_type=stage.stage_type,
            )
            for stage in sorted(revision.stages, key=lambda stage: stage.position)
        ),
        summary=dict(revision.summary) if revision.summary is not None else None,
        input_lineage=_sleep_revision_input_lineage(revision),
        quality_flags=revision.quality_flags,
    )


def _deterministic_sleep_winner(
    first: SleepSession, second: SleepSession
) -> tuple[SleepSession, SleepSession]:
    first_key = (
        _sleep_digest(first),
        _input_lineage_sequence_key(first.input_lineage),
        first.source_origin,
        first.source_key,
    )
    second_key = (
        _sleep_digest(second),
        _input_lineage_sequence_key(second.input_lineage),
        second.source_origin,
        second.source_key,
    )
    return (first, second) if first_key <= second_key else (second, first)


def _with_sleep_conflict_lineage(winner: SleepSession, loser: SleepSession) -> SleepSession:
    """Produce a new immutable-current candidate without changing an old revision."""

    return replace(
        winner,
        input_lineage=_canonical_input_lineage((*winner.input_lineage, *loser.input_lineage)),
        quality_flags=winner.quality_flags | loser.quality_flags | QUALITY_CONFLICT,
    )


def _sleep_revision_input_lineage(revision: SleepSessionRevision) -> InputLineage:
    """Read stored lineage, falling back to the pre-lineage revision shape."""

    metadata = revision.input_lineage
    if metadata == []:
        return (
            (
                revision.provenance.value,
                str(revision.raw_contribution_id) if revision.raw_contribution_id else None,
            ),
        )
    if not isinstance(metadata, list):
        raise PublicationValidationError("sleep revision has malformed input lineage")
    entries: list[tuple[str, str | None]] = []
    for item in metadata:
        if not isinstance(item, dict):
            raise PublicationValidationError("sleep revision has malformed input lineage")
        provenance = item.get("provenance")
        raw_contribution_id = item.get("raw_contribution_id")
        if not isinstance(provenance, str) or (
            raw_contribution_id is not None and not isinstance(raw_contribution_id, str)
        ):
            raise PublicationValidationError("sleep revision has malformed input lineage")
        entries.append((provenance, raw_contribution_id))
    if not entries:
        raise PublicationValidationError("sleep revision has malformed input lineage")
    return _canonical_input_lineage(entries)


def _load_relevant_current_sleep_sessions(
    db: OrmSession, participant_id: uuid.UUID, incoming: Sequence[SleepSession]
) -> dict[tuple[str, str], tuple[CurrentSleepSession, SleepSessionRevision]]:
    """Lock source-key replacements and a bounded interval window for overlap checks."""

    keys = sorted({(item.source_origin, item.source_key) for item in incoming})
    earliest_start = min(_utc_instant(item.start_time_utc) for item in incoming)
    latest_end = max(_utc_instant(item.end_time_utc) for item in incoming)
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


def _load_exact_current_sleep_peers(
    db: OrmSession,
    participant_id: uuid.UUID,
    intervals: set[tuple[datetime, datetime]],
) -> dict[tuple[str, str], tuple[CurrentSleepSession, SleepSessionRevision]]:
    """Lock exact source peers for both sides of a moved sleep replacement."""

    if not intervals:
        return {}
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
            tuple_(
                SleepSessionRevision.start_time_utc,
                SleepSessionRevision.end_time_utc,
            ).in_(sorted(intervals)),
        )
        .with_for_update(of=CurrentSleepSession)
    )
    return {
        (pointer.source_origin, pointer.source_key): (pointer, revision)
        for pointer, revision in db.execute(statement).unique()
    }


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
        (_utc_instant(revision.start_time_utc), _utc_instant(revision.end_time_utc))
        for key, (_, revision) in current.items()
        if key not in replacing_keys
    ]
    intervals.extend(
        (_utc_instant(candidate.start_time_utc), _utc_instant(candidate.end_time_utc))
        for candidate, _, _ in accepted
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
    candidate_start = _utc_instant(candidate.start_time_utc)
    candidate_end = _utc_instant(candidate.end_time_utc)
    previous_end: datetime | None = None
    allowed_stage_types = {"awake", "deep", "light", "rem", "unknown", "asleep", "restless"}
    for stage in candidate.stages:
        if stage.stage_type not in allowed_stage_types:
            raise PublicationValidationError("sleep stage type is unsupported")
        if stage.start_time_utc.tzinfo is None or stage.end_time_utc.tzinfo is None:
            raise PublicationValidationError("sleep stage timestamps must be timezone-aware")
        stage_start = _utc_instant(stage.start_time_utc)
        stage_end = _utc_instant(stage.end_time_utc)
        if stage_end <= stage_start:
            raise PublicationValidationError("sleep stage end_time must be after start_time")
        if stage_start < candidate_start or stage_end > candidate_end:
            raise PublicationValidationError("sleep stage falls outside its session")
        if previous_end is not None and stage_start < previous_end:
            raise PublicationValidationError("sleep stages overlap")
        previous_end = stage_end


def select_current_sleep_sessions(
    db: OrmSession, participant_id: uuid.UUID, local_day: date
) -> list[CanonicalSleepSelection]:
    """Return canonical current sessions for one end-local-date.

    Exact physical sessions from several sources stay as immutable source revisions,
    but this selector exposes one deterministic canonical session and the complete
    server-derived input lineage for charting and later exports.
    """

    return select_current_sleep_sessions_range(db, participant_id, local_day, local_day)


def select_current_sleep_session_index_range(
    db: OrmSession,
    participant_ids: Sequence[uuid.UUID],
    start_local_date: date,
    end_local_date: date,
    *,
    limit: int = 50_000,
) -> list[CanonicalSleepIndex]:
    """Read canonical sleep-date metadata for a bounded cohort without stages.

    Current source revisions sharing one physical interval are fetched together,
    then use the same canonical ordering as the detailed selector.  This avoids
    a participant/day loop and preserves cross-offset reconciliation while
    keeping availability reads independent of stage payload size.
    """

    if end_local_date < start_local_date:
        raise ValueError("end_local_date must not precede start_local_date")
    if not participant_ids:
        return []
    if limit < 1:
        raise ValueError("limit must be positive")
    target_intervals = (
        select(
            CurrentSleepSession.participant_id.label("participant_id"),
            SleepSessionRevision.start_time_utc.label("start_time_utc"),
            SleepSessionRevision.end_time_utc.label("end_time_utc"),
        )
        .join(
            SleepSessionRevision,
            SleepSessionRevision.id == CurrentSleepSession.session_revision_id,
        )
        .where(
            CurrentSleepSession.participant_id.in_(participant_ids),
            SleepSessionRevision.end_local_date.between(start_local_date, end_local_date),
        )
        .distinct()
        .cte("selected_sleep_index_intervals")
    )
    rows = list(
        db.scalars(
            select(SleepSessionRevision)
            .execution_options(populate_existing=True)
            .join(
                CurrentSleepSession,
                CurrentSleepSession.session_revision_id == SleepSessionRevision.id,
            )
            .join(
                target_intervals,
                (CurrentSleepSession.participant_id == target_intervals.c.participant_id)
                & (SleepSessionRevision.start_time_utc == target_intervals.c.start_time_utc)
                & (SleepSessionRevision.end_time_utc == target_intervals.c.end_time_utc),
            )
            .where(CurrentSleepSession.participant_id.in_(participant_ids))
            .order_by(
                CurrentSleepSession.participant_id,
                SleepSessionRevision.start_time_utc,
                SleepSessionRevision.end_time_utc,
                SleepSessionRevision.id,
            )
            .limit(limit + 1)
        )
    )
    if len(rows) > limit:
        raise PublicationValidationError("too many current sleep sessions in the selected range")
    grouped: dict[tuple[uuid.UUID, datetime, datetime], list[SleepSessionRevision]] = {}
    for row in rows:
        grouped.setdefault(
            (row.participant_id, _utc_instant(row.start_time_utc), _utc_instant(row.end_time_utc)),
            [],
        ).append(row)
    result: list[CanonicalSleepIndex] = []
    for _, revisions in sorted(grouped.items()):
        chosen = min(revisions, key=_sleep_revision_sort_key)
        if not start_local_date <= chosen.end_local_date <= end_local_date:
            continue
        result.append(
            CanonicalSleepIndex(
                participant_id=chosen.participant_id,
                session_revision_id=chosen.id,
                end_local_date=chosen.end_local_date,
                provenance=chosen.provenance,
            )
        )
    return result


def select_current_sleep_sessions_range(
    db: OrmSession,
    participant_id: uuid.UUID,
    start_local_date: date,
    end_local_date: date,
    *,
    limit: int = 10_000,
    stage_limit: int = 100_000,
) -> list[CanonicalSleepSelection]:
    """Select canonical current sleep sessions over a local-date interval in bulk.

    One CTE identifies intervals whose source revision appears in the selected
    end-date range.  The enclosing query then brings in all current exact peers
    before canonicalization, preserving the cross-offset reconciliation rule
    without issuing a query for every participant/day.
    """

    if end_local_date < start_local_date:
        raise ValueError("end_local_date must not precede start_local_date")
    if limit < 1:
        raise ValueError("limit must be positive")
    if stage_limit < 0:
        raise ValueError("stage_limit must be non-negative")
    target_intervals = (
        select(
            SleepSessionRevision.start_time_utc.label("start_time_utc"),
            SleepSessionRevision.end_time_utc.label("end_time_utc"),
        )
        .join(
            CurrentSleepSession,
            CurrentSleepSession.session_revision_id == SleepSessionRevision.id,
        )
        .where(
            CurrentSleepSession.participant_id == participant_id,
            SleepSessionRevision.end_local_date.between(start_local_date, end_local_date),
        )
        .distinct()
        .cte("selected_sleep_intervals")
    )
    revision_ids = list(
        db.scalars(
            select(SleepSessionRevision.id)
            .execution_options(populate_existing=True)
            .join(
                CurrentSleepSession,
                CurrentSleepSession.session_revision_id == SleepSessionRevision.id,
            )
            .join(
                target_intervals,
                (SleepSessionRevision.start_time_utc == target_intervals.c.start_time_utc)
                & (SleepSessionRevision.end_time_utc == target_intervals.c.end_time_utc),
            )
            .where(CurrentSleepSession.participant_id == participant_id)
            .order_by(
                SleepSessionRevision.start_time_utc,
                SleepSessionRevision.end_time_utc,
                SleepSessionRevision.id,
            )
            .limit(limit + 1)
        )
    )
    if len(revision_ids) > limit:
        raise PublicationValidationError("too many current sleep sessions in the selected range")
    if not revision_ids:
        return []
    stage_count = db.scalar(
        select(func.count(SleepStageRevision.id)).where(
            SleepStageRevision.session_revision_id.in_(revision_ids)
        )
    )
    if stage_count is not None and stage_count > stage_limit:
        raise PublicationValidationError("too many current sleep stages in the selected range")
    rows = list(
        db.scalars(
            select(SleepSessionRevision)
            .execution_options(populate_existing=True)
            .where(SleepSessionRevision.id.in_(revision_ids))
            .options(selectinload(SleepSessionRevision.stages))
            .order_by(
                SleepSessionRevision.start_time_utc,
                SleepSessionRevision.end_time_utc,
                SleepSessionRevision.id,
            )
        )
    )
    grouped: dict[tuple[datetime, datetime], list[SleepSessionRevision]] = {}
    for row in rows:
        grouped.setdefault(
            (_utc_instant(row.start_time_utc), _utc_instant(row.end_time_utc)), []
        ).append(row)
    selections: list[CanonicalSleepSelection] = []
    for key in sorted(grouped):
        revisions = grouped[key]
        chosen = min(revisions, key=_sleep_revision_sort_key)
        if not start_local_date <= chosen.end_local_date <= end_local_date:
            continue
        lineage = _canonical_input_lineage(
            input_item
            for revision in revisions
            for input_item in _sleep_revision_input_lineage(revision)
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


def _sleep_revision_sort_key(
    revision: SleepSessionRevision,
) -> tuple[str, tuple[tuple[str, str], ...], str, str, str]:
    return (
        revision.semantic_digest,
        _input_lineage_sequence_key(_sleep_revision_input_lineage(revision)),
        revision.source_origin,
        revision.source_key,
        str(revision.id),
    )


def _rebuild_sleep_summary(db: OrmSession, participant_id: uuid.UUID, local_day: date) -> None:
    selections = select_current_sleep_sessions(db, participant_id, local_day)
    if not selections:
        _remove_current_daily_summary(db, participant_id, MetricName.SLEEP, local_day)
        return
    durations = [sleep_minutes(selection.session) for selection in selections]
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


def sleep_minutes(session: SleepSessionRevision) -> Decimal | None:
    """Prefer a source summary, otherwise derive only complete known sleep stages."""

    summary = session.summary
    if type(summary) is dict and type(summary.get("asleep_minutes")) is int:
        asleep_minutes = summary["asleep_minutes"]
        if 0 <= asleep_minutes <= INT64_MAX:
            return _decimal_minutes(Decimal(asleep_minutes))
    if (
        not session.processed
        or session.stages_status != SleepStagesStatus.AVAILABLE
        or not session.stages
    ):
        return None
    session_start = _utc_instant(session.start_time_utc)
    session_end = _utc_instant(session.end_time_utc)
    stages = sorted(
        session.stages,
        key=lambda stage: (stage.position, _utc_instant(stage.start_time_utc)),
    )
    if (
        _utc_instant(stages[0].start_time_utc) != session_start
        or _utc_instant(stages[-1].end_time_utc) != session_end
    ):
        return None
    expected_start = session_start
    for stage in stages:
        stage_start = _utc_instant(stage.start_time_utc)
        stage_end = _utc_instant(stage.end_time_utc)
        if stage_start != expected_start or stage_end <= stage_start:
            return None
        expected_start = stage_end
    if session.sleep_type == SleepType.STAGES:
        asleep_types = {"light", "rem", "deep"}
        allowed_types = asleep_types | {"awake"}
    else:
        asleep_types = {"asleep"}
        allowed_types = asleep_types | {"awake", "restless"}
    if any(stage.stage_type not in allowed_types for stage in stages):
        return None
    microseconds = sum(
        _duration_microseconds(
            _utc_instant(stage.end_time_utc) - _utc_instant(stage.start_time_utc)
        )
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
    additional_lineage: Iterable[str] = (),
    additional_input_lineage: InputLineage = (),
    additional_quality_flags: int = 0,
) -> StepInterval | HeartRateSample:
    lineage = tuple(sorted({*row.lineage, _source_reference(row), additional, *additional_lineage}))
    quality_flags = (
        row.quality_flags | additional_quality_flags | (QUALITY_CONFLICT if conflict else 0)
    )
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


def resolve_source_lineage_metadata(
    db: OrmSession,
    inputs: Sequence[tuple[object, uuid.UUID | None, ProvenanceKind | str]],
) -> list[SourceLineageMetadata]:
    """Resolve raw digests/classification for many immutable revision lineages at once.

    The public result deliberately contains only opaque contribution IDs, content
    digests, provider provenance, and synthetic classification. It never carries
    raw labels, account IDs, source logical keys, or storage paths.
    """

    lineages = [
        _coerce_stored_input_lineage(
            input_lineage,
            raw_contribution_id=raw_contribution_id,
            provenance=provenance,
        )
        for input_lineage, raw_contribution_id, provenance in inputs
    ]
    raw_ids = {
        uuid.UUID(raw_contribution_id)
        for lineage in lineages
        for _, raw_contribution_id in lineage
        if raw_contribution_id is not None
    }
    raw_by_id: dict[str, RawContribution] = {}
    ordered_raw_ids = sorted(raw_ids, key=str)
    for offset in range(0, len(ordered_raw_ids), 1_000):
        raw_id_batch = ordered_raw_ids[offset : offset + 1_000]
        raw_by_id.update(
            {
                str(raw.id): raw
                for raw in db.scalars(
                    select(RawContribution).where(RawContribution.id.in_(raw_id_batch))
                )
            }
        )
    result: list[SourceLineageMetadata] = []
    for lineage in lineages:
        entries: list[dict[str, str | bool]] = []
        statuses: set[str] = set()
        for provenance, raw_contribution_id in lineage:
            if raw_contribution_id is None:
                status = _synthetic_status_without_raw(provenance)
                entry: dict[str, str | bool] = {"provenance": provenance}
                if status != "mixed":
                    entry["synthetic"] = status == "synthetic"
                entries.append(entry)
                statuses.add(status)
                continue
            raw = raw_by_id.get(raw_contribution_id)
            if raw is None:
                raise PublicationValidationError("input lineage raw contribution is unavailable")
            if raw.is_synthetic is None:
                raise PublicationValidationError(
                    "input lineage raw contribution has no verified content classification"
                )
            entry = {
                "provenance": provenance,
                "raw_contribution_id": raw_contribution_id,
                "content_digest": raw.content_digest,
                "synthetic": raw.is_synthetic,
            }
            entries.append(entry)
            statuses.add("synthetic" if raw.is_synthetic else "non_synthetic")
        result.append(
            SourceLineageMetadata(
                entries=tuple(entries),
                synthetic_status=_combine_synthetic_statuses(statuses),
            )
        )
    return result


def _coerce_stored_input_lineage(
    input_lineage: object,
    *,
    raw_contribution_id: uuid.UUID | None,
    provenance: ProvenanceKind | str,
) -> InputLineage:
    """Validate JSON/tuple lineage without exposing malformed source metadata."""

    entries: list[tuple[str, str | None]] = []
    if isinstance(input_lineage, (list, tuple)):
        for item in input_lineage:
            if isinstance(item, dict):
                item_provenance = item.get("provenance")
                item_raw_id = item.get("raw_contribution_id")
            elif isinstance(item, tuple) and len(item) == 2:
                item_provenance, item_raw_id = item
            else:
                raise PublicationValidationError("input lineage is malformed")
            if not isinstance(item_provenance, str):
                raise PublicationValidationError("input lineage is malformed")
            if item_raw_id is not None and not isinstance(item_raw_id, (str, uuid.UUID)):
                raise PublicationValidationError("input lineage is malformed")
            entries.append(
                (
                    item_provenance,
                    (
                        _canonical_raw_contribution_id(item_raw_id)
                        if item_raw_id is not None
                        else None
                    ),
                )
            )
    elif input_lineage is not None:
        raise PublicationValidationError("input lineage is malformed")
    if not entries:
        value = provenance.value if isinstance(provenance, ProvenanceKind) else provenance
        entries.append((value, str(raw_contribution_id) if raw_contribution_id else None))
    return _canonical_input_lineage(entries)


def _canonical_raw_contribution_id(value: str | uuid.UUID) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError as error:
        raise PublicationValidationError("input lineage is malformed") from error


def _synthetic_status_without_raw(provenance: str) -> str:
    if provenance in {ProvenanceKind.MOCK.value, ProvenanceKind.DEMO_SUMMARY.value}:
        return "synthetic"
    if provenance == ProvenanceKind.MIXED.value:
        return "mixed"
    if provenance in {ProvenanceKind.UPLOAD.value, ProvenanceKind.GOOGLE_HEALTH.value}:
        raise PublicationValidationError("input lineage requires raw contribution classification")
    raise PublicationValidationError("input lineage has unsupported provenance")


def _combine_synthetic_statuses(statuses: set[str]) -> str:
    if not statuses:
        raise PublicationValidationError("input lineage is empty")
    if "mixed" in statuses or len(statuses) > 1:
        return "mixed"
    return statuses.pop()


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


def _reconciliation_dates(seed_dates: set[date]) -> tuple[set[date], set[date]]:
    """Return fixed write and read-context windows for metric reconciliation.

    A source move can affect its old and new dates, plus any physical peer up
    to three local dates away (36-hour duration and +/-18-hour offsets).  The
    second, read-only halo completes groups touching those write dates without
    recursively promoting a context edge into a new write window.
    """

    write_dates = set(seed_dates)
    write_dates.update(_nearby_dates(seed_dates))
    context_dates = set(write_dates)
    context_dates.update(_nearby_dates(write_dates))
    return write_dates, context_dates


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
