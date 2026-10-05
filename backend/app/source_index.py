"""Private current-source snapshot index for bounded metric reconciliation.

This module deliberately has no API surface.  Publication owns the enclosing
transaction and canonicalization rules; this boundary persists and reads the
lossless source candidates that canonical display partitions do not retain.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import aliased

from app.models import (
    CurrentObservationIdentity,
    PartitionMetric,
    ProvenanceKind,
    SourceObservationSnapshot,
)
from app.normalization import HeartRateSample, StepInterval
from app.storage import PrivateStorage

SourceRow = StepInterval | HeartRateSample
MeasurementDigest = Callable[[SourceRow], str]
MAX_RECONCILIATION_SOURCE_ROWS = 200_000


class SourceIndexError(ValueError):
    """A durable source-snapshot/index invariant could not be satisfied."""


def persist_source_candidates(
    db: OrmSession,
    storage: PrivateStorage,
    *,
    participant_id: uuid.UUID,
    metric: PartitionMetric,
    provenance: ProvenanceKind,
    raw_contribution_id: uuid.UUID | None,
    candidates: Sequence[SourceRow],
    identities: dict[tuple[str, str], CurrentObservationIdentity],
    measurement_digest: MeasurementDigest,
) -> None:
    """Write one immutable source batch and repoint accepted logical identities."""

    if not candidates:
        return
    stored = storage.write_source_snapshot(participant_id, metric.value, candidates)
    snapshot = SourceObservationSnapshot(
        participant_id=participant_id,
        metric=metric,
        relative_path=stored.relative_path,
        content_digest=stored.content_digest,
        row_count=stored.row_count,
        provenance=provenance,
        raw_contribution_id=raw_contribution_id,
    )
    db.add(snapshot)
    db.flush()
    for row_index, row in enumerate(candidates):
        key = (row.source_origin, row.source_key)
        identity = identities.get(key)
        if identity is None:
            identity = CurrentObservationIdentity(
                participant_id=participant_id,
                metric=metric,
                source_origin=row.source_origin,
                source_key=row.source_key,
                source_revision=row.source_revision,
                semantic_digest=measurement_digest(row),
                local_date=row.local_date,
            )
            db.add(identity)
            identities[key] = identity
        _replace_identity_source_row(identity, row, snapshot.id, row_index, measurement_digest)
    # The application session disables autoflush.  Publication must query these
    # new source rows with locks immediately after this operation.
    db.flush()


def load_heart_rate_day_identities(db: OrmSession, *, participant_id: uuid.UUID, local_day: date):
    """Load a single local day plus its exact physical-time peers.

    Heart-rate samples are instants, not overlapping intervals. An SQL semijoin
    includes equivalent instants recorded with other offsets without materializing
    a multi-day halo of unrelated high-frequency readings.
    """
    primary = aliased(CurrentObservationIdentity)
    times = select(primary.sample_time_utc).where(
        primary.participant_id == participant_id,
        primary.metric == PartitionMetric.HEART_RATE,
        primary.local_date == local_day,
    )
    identities = list(
        db.scalars(
            select(CurrentObservationIdentity)
            .where(
                CurrentObservationIdentity.participant_id == participant_id,
                CurrentObservationIdentity.metric == PartitionMetric.HEART_RATE,
                CurrentObservationIdentity.sample_time_utc.in_(times),
            )
            .execution_options(populate_existing=True)
            .order_by(CurrentObservationIdentity.id)
            .limit(MAX_RECONCILIATION_SOURCE_ROWS + 1)
            .with_for_update()
        )
    )
    if len(identities) > MAX_RECONCILIATION_SOURCE_ROWS:
        raise SourceIndexError("too many source observations in one heart-rate day")
    return identities


def load_candidate_identities(
    db: OrmSession,
    *,
    participant_id: uuid.UUID,
    metric: PartitionMetric,
    candidate_dates: set[date],
) -> list[CurrentObservationIdentity]:
    """Lock the bounded local-date window of current source candidates.

    The SQL cap deliberately applies before materializing ORM rows.  A malformed
    wide import must fail predictably rather than allocate an unbounded Python
    list before the reconciliation limit can be checked.
    """

    if not candidate_dates:
        return []
    identities = list(
        db.scalars(
            select(CurrentObservationIdentity)
            .execution_options(populate_existing=True)
            .where(
                CurrentObservationIdentity.participant_id == participant_id,
                CurrentObservationIdentity.metric == metric,
                CurrentObservationIdentity.local_date.in_(sorted(candidate_dates)),
            )
            .order_by(CurrentObservationIdentity.id)
            .limit(MAX_RECONCILIATION_SOURCE_ROWS + 1)
            .with_for_update()
        )
    )
    if len(identities) > MAX_RECONCILIATION_SOURCE_ROWS:
        raise SourceIndexError(
            "too many current source observations in the reconciliation window; split the import"
        )
    return identities


def read_current_source_rows(
    db: OrmSession,
    storage: PrivateStorage,
    *,
    metric: PartitionMetric,
    identities: Sequence[CurrentObservationIdentity],
    measurement_digest: MeasurementDigest,
) -> list[SourceRow]:
    """Read the selected current source rows by snapshot ordinal, not by history scan."""

    snapshot_ids = {identity.source_snapshot_id for identity in identities}
    if None in snapshot_ids or any(identity.source_row_index is None for identity in identities):
        raise SourceIndexError(
            "current source metadata predates snapshot reconciliation; re-import the affected data"
        )
    non_null_snapshot_ids = {snapshot_id for snapshot_id in snapshot_ids if snapshot_id is not None}
    snapshots = {
        snapshot.id: snapshot
        for snapshot in db.scalars(
            select(SourceObservationSnapshot)
            .execution_options(populate_existing=True)
            .where(SourceObservationSnapshot.id.in_(non_null_snapshot_ids))
        )
    }
    if len(snapshots) != len(non_null_snapshot_ids):
        raise SourceIndexError("a current source snapshot is unavailable")
    locations: list[tuple[str, int]] = []
    for identity in identities:
        snapshot_id = identity.source_snapshot_id
        row_index = identity.source_row_index
        if snapshot_id is None or row_index is None:
            raise SourceIndexError("a current source snapshot row is unavailable")
        snapshot = snapshots[snapshot_id]
        if snapshot.participant_id != identity.participant_id or snapshot.metric != metric:
            raise SourceIndexError("a current source snapshot has an invalid scope")
        if row_index >= snapshot.row_count:
            raise SourceIndexError("a current source snapshot row is unavailable")
        locations.append((snapshot.relative_path, row_index))
    rows = storage.read_source_snapshot_rows(metric.value, locations)
    for identity, row in zip(identities, rows, strict=True):
        if (
            row.source_origin != identity.source_origin
            or row.source_key != identity.source_key
            or row.source_revision != identity.source_revision
            or measurement_digest(row) != identity.semantic_digest
        ):
            raise SourceIndexError("a current source snapshot row does not match its index")
    return rows


def _replace_identity_source_row(
    identity: CurrentObservationIdentity,
    row: SourceRow,
    snapshot_id: uuid.UUID,
    row_index: int,
    measurement_digest: MeasurementDigest,
) -> None:
    identity.source_revision = row.source_revision
    identity.semantic_digest = measurement_digest(row)
    identity.local_date = row.local_date
    identity.source_snapshot_id = snapshot_id
    identity.source_row_index = row_index
    if isinstance(row, StepInterval):
        identity.start_time_utc = row.start_time_utc
        identity.end_time_utc = row.end_time_utc
        identity.sample_time_utc = None
    else:
        identity.start_time_utc = None
        identity.end_time_utc = None
        identity.sample_time_utc = row.sample_time_utc
