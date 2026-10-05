"""Authorization-first read models for the Fieldwork research workspace.

The module intentionally exposes only coded participant identities.  It is the
single boundary used by both researcher routes (which require one explicit
study) and patient routes (which require ownership), so callers never need to
resolve a private storage path before checking permission.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session as OrmSession

from app.access import AccessDenied
from app.models import (
    ConsentRecord,
    ConsentStatus,
    CurrentDailySummary,
    CurrentDatasetPartition,
    DailySummaryRevision,
    Enrollment,
    EnrollmentStatus,
    Membership,
    MembershipRole,
    MetricName,
    Participant,
    PartitionMetric,
    Study,
    User,
)
from app.publication import (
    PublicationValidationError,
    resolve_source_lineage_metadata,
    select_current_dataset,
    select_current_sleep_session_index_range,
    select_current_sleep_sessions_range,
    sleep_minutes,
)
from app.storage import PrivateStorage

MAX_DAILY_RANGE_DAYS = 1_096
# Detail-date lists read current pointer metadata only, so they support the
# same full three-calendar-year navigation window as daily summaries.
MAX_DETAIL_RANGE_DAYS = MAX_DAILY_RANGE_DAYS
MAX_INTRADAY_POINTS = 10_000
MAX_COMPARISON_PARTICIPANTS = 100
MAX_COHORT_DATE_COVERAGE_CELLS = 50_000
MAX_SLEEP_INDEX_ROWS = 50_000
COMPARISON_LINEAGE_BATCH_SIZE = 1_000
HEART_RATE_COMPARISON_AGGREGATION = (
    "unweighted arithmetic mean of available daily means; not resting heart rate"
)


class ResearchLimitError(ValueError):
    """A request is valid in principle but exceeds an intentional read bound."""


@dataclass(frozen=True)
class ResearchStudy:
    id: uuid.UUID
    code: str


@dataclass(frozen=True)
class ResearchParticipant:
    id: uuid.UUID
    participant_code: str


@dataclass(frozen=True)
class DailyTrend:
    local_date: date
    metric: MetricName
    value_integer: int | None
    value_decimal: Decimal | None
    observed_count: int | None
    raw_observation_count: int | None
    provenance: str
    conflict_count: int
    summary_revision_id: uuid.UUID


@dataclass(frozen=True)
class MetricCoverage:
    metric: MetricName
    first_date: date
    last_date: date
    available_days: int
    raw_detail_days: int
    raw_detail_session_count: int | None


@dataclass(frozen=True)
class CohortCoverage:
    participant_id: uuid.UUID
    participant_code: str
    coverage: tuple[MetricCoverage, ...]


@dataclass(frozen=True)
class MetricDateAvailability:
    local_date: date
    metric: MetricName
    daily_available: bool
    raw_detail_available: bool
    raw_detail_session_count: int | None
    provenance: str | None


@dataclass(frozen=True)
class CohortDateCoverage:
    participant_id: uuid.UUID
    participant_code: str
    rows: tuple[MetricDateAvailability, ...]


@dataclass(frozen=True)
class AvailableDateRange:
    daily_first_date: date | None
    daily_last_date: date | None
    raw_first_date: date | None
    raw_last_date: date | None


@dataclass(frozen=True)
class CohortAvailableDateRange:
    participant_count: int
    daily_first_date: date | None
    daily_last_date: date | None
    raw_first_date: date | None
    raw_last_date: date | None


@dataclass(frozen=True)
class DescriptiveComparison:
    participant_id: uuid.UUID
    participant_code: str
    metric: MetricName
    available_days: int
    value_days: int
    value_integer: int | None
    value_decimal: Decimal | None
    session_count: int | None
    aggregation: str
    provenance: tuple[str, ...]
    synthetic_status: str


@dataclass(frozen=True)
class IntradaySteps:
    start_time_utc: object
    end_time_utc: object
    start_offset_seconds: int
    end_offset_seconds: int
    count: int


@dataclass(frozen=True)
class IntradayHeartRate:
    sample_time_utc: object
    offset_seconds: int
    beats_per_minute: Decimal


@dataclass(frozen=True)
class IntradayStepsSeries:
    rows: tuple[IntradaySteps, ...]
    original_observation_count: int
    aggregation: str
    provenance: str | None


@dataclass(frozen=True)
class IntradayHeartRateSeries:
    rows: tuple[IntradayHeartRate, ...]
    original_observation_count: int
    aggregation: str
    provenance: str | None


@dataclass(frozen=True)
class SleepStageDetail:
    position: int
    start_time_utc: object
    end_time_utc: object
    start_offset_seconds: int
    end_offset_seconds: int
    stage_type: str


@dataclass(frozen=True)
class SleepSessionDetail:
    session_revision_id: uuid.UUID
    contributing_revision_ids: tuple[uuid.UUID, ...]
    end_local_date: date
    start_time_utc: object
    end_time_utc: object
    start_offset_seconds: int
    end_offset_seconds: int
    sleep_type: str
    processed: bool
    stages_status: str
    asleep_minutes: Decimal | None
    provenance: str
    synthetic: bool | None
    synthetic_status: str
    stages: tuple[SleepStageDetail, ...]


def require_research_study(db: OrmSession, user: User, study_id: uuid.UUID) -> Study:
    """Require an active research membership in precisely the requested study.

    This check deliberately happens before any participant relation is examined.
    A membership in another study, participant ownership, and global admin status
    are all irrelevant to a researcher request for this study.
    """

    study = db.scalar(select(Study).where(Study.id == study_id, Study.is_active.is_(True)))
    if study is None:
        raise AccessDenied("The selected study is unavailable.")
    membership = db.scalar(
        select(Membership.id).where(
            Membership.user_id == user.id,
            Membership.study_id == study.id,
            Membership.role == MembershipRole.RESEARCHER,
            Membership.is_active.is_(True),
        )
    )
    if membership is None:
        raise AccessDenied("An active researcher membership in the selected study is required.")
    return study


def list_research_studies(db: OrmSession, user: User) -> list[ResearchStudy]:
    """List only active studies in which the caller currently researches."""

    return [
        ResearchStudy(id=study.id, code=study.code)
        for study in db.scalars(
            select(Study)
            .join(Membership, Membership.study_id == Study.id)
            .where(
                Membership.user_id == user.id,
                Membership.role == MembershipRole.RESEARCHER,
                Membership.is_active.is_(True),
                Study.is_active.is_(True),
            )
            .order_by(Study.code)
        )
    ]


def list_research_participants(
    db: OrmSession, user: User, study_id: uuid.UUID
) -> list[ResearchParticipant]:
    """Return coded participants with active eligible, consented sharing in one study."""

    require_research_study(db, user, study_id)
    return [
        ResearchParticipant(id=participant.id, participant_code=participant.participant_code)
        for participant in db.scalars(
            _authorized_participants_statement(study_id).order_by(Participant.participant_code)
        )
    ]


def daily_trends(
    db: OrmSession,
    user: User,
    participant_id: uuid.UUID,
    *,
    start_date: date,
    end_date: date,
    study_id: uuid.UUID | None = None,
    metrics: tuple[MetricName, ...] | None = None,
) -> list[DailyTrend]:
    """Read canonical daily summaries; missing days stay absent from the result."""

    _validate_date_range(start_date, end_date, maximum_days=MAX_DAILY_RANGE_DAYS)
    _authorize_read_scope(db, user, participant_id, study_id=study_id)
    statement = (
        select(DailySummaryRevision)
        .join(
            CurrentDailySummary,
            CurrentDailySummary.summary_revision_id == DailySummaryRevision.id,
        )
        .where(
            CurrentDailySummary.participant_id == participant_id,
            CurrentDailySummary.local_date.between(start_date, end_date),
        )
        .order_by(CurrentDailySummary.local_date, CurrentDailySummary.metric)
    )
    if metrics:
        statement = statement.where(CurrentDailySummary.metric.in_(metrics))
    return [
        DailyTrend(
            local_date=row.local_date,
            metric=row.metric,
            value_integer=row.value_integer,
            value_decimal=row.value_decimal,
            observed_count=row.observed_count,
            raw_observation_count=row.raw_observation_count,
            provenance=row.provenance.value,
            conflict_count=row.conflict_count,
            summary_revision_id=row.id,
        )
        for row in db.scalars(statement)
    ]


def metric_coverage(
    db: OrmSession,
    user: User,
    participant_id: uuid.UUID,
    *,
    start_date: date,
    end_date: date,
    study_id: uuid.UUID | None = None,
) -> list[MetricCoverage]:
    """Return availability counts, never adherence or wear-time claims."""

    _validate_date_range(start_date, end_date, maximum_days=MAX_DAILY_RANGE_DAYS)
    _authorize_read_scope(db, user, participant_id, study_id=study_id)
    rows = db.execute(
        select(
            CurrentDailySummary.metric,
            func.min(CurrentDailySummary.local_date),
            func.max(CurrentDailySummary.local_date),
            func.count(CurrentDailySummary.id),
        )
        .where(
            CurrentDailySummary.participant_id == participant_id,
            CurrentDailySummary.local_date.between(start_date, end_date),
        )
        .group_by(CurrentDailySummary.metric)
        .order_by(CurrentDailySummary.metric)
    )
    partition_detail_days = {
        MetricName(metric.value): int(count)
        for metric, count in db.execute(
            select(CurrentDatasetPartition.metric, func.count(CurrentDatasetPartition.id))
            .where(
                CurrentDatasetPartition.participant_id == participant_id,
                CurrentDatasetPartition.local_date.between(start_date, end_date),
            )
            .group_by(CurrentDatasetPartition.metric)
        )
    }
    sleep_index = _canonical_sleep_index(
        db, (participant_id,), start_date=start_date, end_date=end_date
    )
    sleep_detail_days = {item.end_local_date for item in sleep_index}
    return [
        MetricCoverage(
            metric=metric,
            first_date=first_date,
            last_date=last_date,
            available_days=available_days,
            raw_detail_days=(
                len(sleep_detail_days)
                if metric == MetricName.SLEEP
                else partition_detail_days.get(metric, 0)
            ),
            raw_detail_session_count=(
                len(sleep_index) if metric == MetricName.SLEEP and sleep_index else None
            ),
        )
        for metric, first_date, last_date, available_days in rows
    ]


def cohort_coverage(
    db: OrmSession,
    user: User,
    study_id: uuid.UUID,
    *,
    participant_ids: tuple[uuid.UUID, ...],
    start_date: date,
    end_date: date,
) -> list[CohortCoverage]:
    """Fetch a selected, authorized cohort's coverage in one grouped SQL query."""

    _validate_date_range(start_date, end_date, maximum_days=MAX_DAILY_RANGE_DAYS)
    participants = require_participants_authorized_in_study(db, user, study_id, participant_ids)
    rows = db.execute(
        select(
            CurrentDailySummary.participant_id,
            CurrentDailySummary.metric,
            func.min(CurrentDailySummary.local_date),
            func.max(CurrentDailySummary.local_date),
            func.count(CurrentDailySummary.id),
        )
        .where(
            CurrentDailySummary.participant_id.in_(participant_ids),
            CurrentDailySummary.local_date.between(start_date, end_date),
        )
        .group_by(CurrentDailySummary.participant_id, CurrentDailySummary.metric)
    )
    partition_detail_days = {
        (participant_id, MetricName(metric.value)): int(count)
        for participant_id, metric, count in db.execute(
            select(
                CurrentDatasetPartition.participant_id,
                CurrentDatasetPartition.metric,
                func.count(CurrentDatasetPartition.id),
            )
            .where(
                CurrentDatasetPartition.participant_id.in_(participant_ids),
                CurrentDatasetPartition.local_date.between(start_date, end_date),
            )
            .group_by(
                CurrentDatasetPartition.participant_id,
                CurrentDatasetPartition.metric,
            )
        )
    }
    sleep_index = _canonical_sleep_index(
        db, participant_ids, start_date=start_date, end_date=end_date
    )
    sleep_dates_by_participant: dict[uuid.UUID, set[date]] = {}
    sleep_session_counts: dict[uuid.UUID, int] = {}
    for item in sleep_index:
        sleep_dates_by_participant.setdefault(item.participant_id, set()).add(item.end_local_date)
        sleep_session_counts[item.participant_id] = (
            sleep_session_counts.get(item.participant_id, 0) + 1
        )
    grouped: dict[uuid.UUID, list[MetricCoverage]] = {item.id: [] for item in participants}
    for participant_id, metric, first_date, last_date, available_days in rows:
        grouped[participant_id].append(
            MetricCoverage(
                metric=metric,
                first_date=first_date,
                last_date=last_date,
                available_days=available_days,
                raw_detail_days=(
                    len(sleep_dates_by_participant.get(participant_id, set()))
                    if metric == MetricName.SLEEP
                    else partition_detail_days.get((participant_id, metric), 0)
                ),
                raw_detail_session_count=(
                    sleep_session_counts.get(participant_id) if metric == MetricName.SLEEP else None
                ),
            )
        )
    return [
        CohortCoverage(
            participant_id=participant.id,
            participant_code=participant.participant_code,
            coverage=tuple(sorted(grouped[participant.id], key=lambda item: item.metric.value)),
        )
        for participant in participants
    ]


def cohort_date_coverage(
    db: OrmSession,
    user: User,
    study_id: uuid.UUID,
    *,
    participant_ids: tuple[uuid.UUID, ...],
    start_date: date,
    end_date: date,
) -> list[CohortDateCoverage]:
    """Return a bounded daily/raw availability matrix using one bulk index query."""

    _validate_date_range(start_date, end_date, maximum_days=MAX_DAILY_RANGE_DAYS)
    participants = require_participants_authorized_in_study(db, user, study_id, participant_ids)
    calendar_days = (end_date - start_date).days + 1
    metrics = tuple(MetricName)
    if len(participants) * calendar_days * len(metrics) > MAX_COHORT_DATE_COVERAGE_CELLS:
        raise ResearchLimitError("The requested cohort date-coverage matrix exceeds its limit.")
    records = {
        (participant_id, local_date, metric): (raw_partition_id is not None, provenance.value)
        for participant_id, local_date, metric, raw_partition_id, provenance in db.execute(
            select(
                CurrentDailySummary.participant_id,
                CurrentDailySummary.local_date,
                CurrentDailySummary.metric,
                CurrentDatasetPartition.id,
                DailySummaryRevision.provenance,
            )
            .join(
                DailySummaryRevision,
                DailySummaryRevision.id == CurrentDailySummary.summary_revision_id,
            )
            .outerjoin(
                CurrentDatasetPartition,
                (CurrentDatasetPartition.participant_id == CurrentDailySummary.participant_id)
                & (CurrentDatasetPartition.local_date == CurrentDailySummary.local_date)
                & (CurrentDatasetPartition.metric == CurrentDailySummary.metric),
            )
            .where(
                CurrentDailySummary.participant_id.in_(participant_ids),
                CurrentDailySummary.local_date.between(start_date, end_date),
            )
        )
    }
    sleep_index = _canonical_sleep_index(
        db, participant_ids, start_date=start_date, end_date=end_date
    )
    sleep_sessions_by_date: dict[tuple[uuid.UUID, date], int] = {}
    for item in sleep_index:
        key = (item.participant_id, item.end_local_date)
        sleep_sessions_by_date[key] = sleep_sessions_by_date.get(key, 0) + 1
    dates = tuple(start_date + timedelta(days=offset) for offset in range(calendar_days))
    response: list[CohortDateCoverage] = []
    for participant in participants:
        rows: list[MetricDateAvailability] = []
        for local_date in dates:
            for metric in metrics:
                record = records.get((participant.id, local_date, metric))
                session_count = (
                    sleep_sessions_by_date.get((participant.id, local_date))
                    if metric == MetricName.SLEEP
                    else None
                )
                rows.append(
                    MetricDateAvailability(
                        local_date=local_date,
                        metric=metric,
                        daily_available=record is not None,
                        raw_detail_available=(
                            session_count is not None
                            if metric == MetricName.SLEEP
                            else record is not None and record[0]
                        ),
                        raw_detail_session_count=session_count,
                        provenance=record[1] if record is not None else None,
                    )
                )
        response.append(
            CohortDateCoverage(
                participant_id=participant.id,
                participant_code=participant.participant_code,
                rows=tuple(rows),
            )
        )
    return response


def descriptive_comparison(
    db: OrmSession,
    user: User,
    study_id: uuid.UUID | None,
    *,
    participant_ids: tuple[uuid.UUID, ...],
    start_date: date,
    end_date: date,
    metrics: tuple[MetricName, ...] | None = None,
) -> list[DescriptiveComparison]:
    """Compute labeled descriptive summaries without clinical or inferential claims."""

    _validate_date_range(start_date, end_date, maximum_days=MAX_DAILY_RANGE_DAYS)
    if study_id is None:
        if len(participant_ids) != 1:
            raise ResearchLimitError("A patient comparison is limited to the current participant.")
        _authorize_read_scope(db, user, participant_ids[0], study_id=None)
        participant = db.get(Participant, participant_ids[0])
        if participant is None:
            raise AccessDenied("The current patient can only read their own data.")
        participants = [
            ResearchParticipant(id=participant.id, participant_code=participant.participant_code)
        ]
    else:
        participants = require_participants_authorized_in_study(db, user, study_id, participant_ids)
    selected_metrics = metrics or tuple(MetricName)
    if not selected_metrics or len(set(selected_metrics)) != len(selected_metrics):
        raise ResearchLimitError("At least one distinct metric must be selected.")
    summary_rows = db.execute(
        select(
            CurrentDailySummary.participant_id,
            CurrentDailySummary.metric,
            func.count(CurrentDailySummary.id),
            func.sum(DailySummaryRevision.value_integer),
            func.avg(DailySummaryRevision.value_decimal),
            func.count(DailySummaryRevision.value_integer),
            func.count(DailySummaryRevision.value_decimal),
            func.sum(DailySummaryRevision.observed_count),
            func.count(DailySummaryRevision.observed_count),
            func.array_agg(DailySummaryRevision.id),
        )
        .join(
            DailySummaryRevision,
            DailySummaryRevision.id == CurrentDailySummary.summary_revision_id,
        )
        .where(
            CurrentDailySummary.participant_id.in_(participant_ids),
            CurrentDailySummary.local_date.between(start_date, end_date),
            CurrentDailySummary.metric.in_(selected_metrics),
        )
        .group_by(CurrentDailySummary.participant_id, CurrentDailySummary.metric)
    )
    summaries: dict[tuple[uuid.UUID, MetricName], tuple[object, ...]] = {}
    summary_revision_ids: dict[tuple[uuid.UUID, MetricName], tuple[uuid.UUID, ...]] = {}
    for (
        participant_id,
        metric,
        available_days,
        integer_total,
        decimal_daily_mean,
        integer_value_days,
        decimal_value_days,
        session_count,
        session_count_value_days,
        selected_revision_ids,
    ) in summary_rows:
        key = (participant_id, metric)
        summaries[key] = (
            available_days,
            integer_total,
            decimal_daily_mean,
            integer_value_days,
            decimal_value_days,
            session_count,
            session_count_value_days,
        )
        summary_revision_ids[key] = tuple(selected_revision_ids)
    lineage_by_summary = _comparison_lineage_metadata(
        db,
        summary_revision_ids=summary_revision_ids,
    )
    result: list[DescriptiveComparison] = []
    for participant in participants:
        for metric in selected_metrics:
            values = summaries.get((participant.id, metric))
            if values is None:
                continue
            (
                available_days,
                integer_total,
                decimal_daily_mean,
                integer_value_days,
                decimal_value_days,
                session_count,
                session_count_value_days,
            ) = values
            if metric == MetricName.STEPS:
                aggregation = "sum of available canonical daily step totals"
                value_integer = int(integer_total) if integer_total is not None else None
                value_decimal = None
                value_days = int(integer_value_days)
                sessions = None
            elif metric == MetricName.HEART_RATE:
                aggregation = HEART_RATE_COMPARISON_AGGREGATION
                value_integer = None
                value_decimal = (
                    Decimal(decimal_daily_mean) if decimal_daily_mean is not None else None
                )
                value_days = int(decimal_value_days)
                sessions = None
            else:
                aggregation = "unweighted arithmetic mean of available daily minutes asleep"
                value_integer = None
                value_decimal = (
                    Decimal(decimal_daily_mean) if decimal_daily_mean is not None else None
                )
                value_days = int(decimal_value_days)
                sessions = (
                    int(session_count)
                    if session_count is not None
                    and int(session_count_value_days) == int(available_days)
                    else None
                )
            result.append(
                DescriptiveComparison(
                    participant_id=participant.id,
                    participant_code=participant.participant_code,
                    metric=metric,
                    available_days=int(available_days),
                    value_days=value_days,
                    value_integer=value_integer,
                    value_decimal=value_decimal,
                    session_count=sessions,
                    aggregation=aggregation,
                    provenance=lineage_by_summary[(participant.id, metric)][0],
                    synthetic_status=lineage_by_summary[(participant.id, metric)][1],
                )
            )
    return result


def _comparison_lineage_metadata(
    db: OrmSession,
    *,
    summary_revision_ids: dict[tuple[uuid.UUID, MetricName], tuple[uuid.UUID, ...]],
) -> dict[tuple[uuid.UUID, MetricName], tuple[tuple[str, ...], str]]:
    """Resolve the exact immutable revisions selected with the comparison values.

    The aggregate statement captures both values and current revision IDs under
    one PostgreSQL statement snapshot.  Later publication may move a current
    pointer, but it cannot alter those immutable revisions or their lineage.
    """

    key_by_revision_id: dict[uuid.UUID, tuple[uuid.UUID, MetricName]] = {}
    for key, revision_ids in summary_revision_ids.items():
        for revision_id in revision_ids:
            if revision_id in key_by_revision_id:
                raise ResearchLimitError("A comparison selected one summary revision twice.")
            key_by_revision_id[revision_id] = key
    provenance_by_key: dict[tuple[uuid.UUID, MetricName], set[str]] = {}
    statuses_by_key: dict[tuple[uuid.UUID, MetricName], set[str]] = {}

    def add_batch(rows: list[DailySummaryRevision]) -> None:
        try:
            metadata = resolve_source_lineage_metadata(
                db,
                [(row.input_lineage, None, row.provenance) for row in rows],
            )
        except PublicationValidationError as error:
            raise ResearchLimitError(
                "The selected comparison has an invalid immutable input lineage."
            ) from error
        for row, lineage in zip(rows, metadata, strict=True):
            key = key_by_revision_id.get(row.id)
            if key is None or key != (row.participant_id, row.metric):
                raise ResearchLimitError("The selected comparison revisions are inconsistent.")
            provenance_by_key.setdefault(key, set()).update(
                str(entry["provenance"]) for entry in lineage.entries
            )
            statuses_by_key.setdefault(key, set()).add(lineage.synthetic_status)

    revision_ids = tuple(key_by_revision_id)
    for offset in range(0, len(revision_ids), COMPARISON_LINEAGE_BATCH_SIZE):
        revision_id_batch = revision_ids[offset : offset + COMPARISON_LINEAGE_BATCH_SIZE]
        summaries = list(
            db.scalars(
                select(DailySummaryRevision)
                .execution_options(populate_existing=True)
                .where(DailySummaryRevision.id.in_(revision_id_batch))
            )
        )
        if len(summaries) != len(revision_id_batch):
            raise ResearchLimitError("The selected comparison revisions are unavailable.")
        add_batch(summaries)

    result: dict[tuple[uuid.UUID, MetricName], tuple[tuple[str, ...], str]] = {}
    for key, provenance in provenance_by_key.items():
        statuses = statuses_by_key[key]
        synthetic_status = (
            "mixed" if "mixed" in statuses or len(statuses) > 1 else next(iter(statuses))
        )
        result[key] = (tuple(sorted(provenance)), synthetic_status)
    return result


def available_date_range(
    db: OrmSession,
    user: User,
    participant_id: uuid.UUID,
    *,
    study_id: uuid.UUID | None = None,
) -> AvailableDateRange:
    """Return actual visible daily and stored-detail bounds without guessing dates."""

    _authorize_read_scope(db, user, participant_id, study_id=study_id)
    daily_first_date, daily_last_date, raw_first_date, raw_last_date = _available_date_bounds(
        db, (participant_id,)
    )
    return AvailableDateRange(
        daily_first_date=daily_first_date,
        daily_last_date=daily_last_date,
        raw_first_date=raw_first_date,
        raw_last_date=raw_last_date,
    )


def cohort_available_date_range(
    db: OrmSession,
    user: User,
    study_id: uuid.UUID,
    *,
    participant_ids: tuple[uuid.UUID, ...] | None = None,
) -> CohortAvailableDateRange:
    """Return one study/cohort's actual bounds without per-participant reads."""

    if participant_ids is None:
        require_research_study(db, user, study_id)
        participants = list(
            db.scalars(
                _authorized_participants_statement(study_id)
                .order_by(Participant.participant_code)
                .limit(MAX_COMPARISON_PARTICIPANTS + 1)
            )
        )
        if len(participants) > MAX_COMPARISON_PARTICIPANTS:
            raise ResearchLimitError("The study cohort exceeds the available-range limit.")
    else:
        participants = require_participants_authorized_in_study(db, user, study_id, participant_ids)
    selected_ids = tuple(item.id for item in participants)
    daily_first_date, daily_last_date, raw_first_date, raw_last_date = _available_date_bounds(
        db, selected_ids
    )
    return CohortAvailableDateRange(
        participant_count=len(selected_ids),
        daily_first_date=daily_first_date,
        daily_last_date=daily_last_date,
        raw_first_date=raw_first_date,
        raw_last_date=raw_last_date,
    )


def _available_date_bounds(
    db: OrmSession, participant_ids: tuple[uuid.UUID, ...]
) -> tuple[date | None, date | None, date | None, date | None]:
    if not participant_ids:
        return None, None, None, None
    daily_first_date, daily_last_date = db.execute(
        select(
            func.min(CurrentDailySummary.local_date),
            func.max(CurrentDailySummary.local_date),
        ).where(CurrentDailySummary.participant_id.in_(participant_ids))
    ).one()
    partition_first_date, partition_last_date = db.execute(
        select(
            func.min(CurrentDatasetPartition.local_date),
            func.max(CurrentDatasetPartition.local_date),
        ).where(CurrentDatasetPartition.participant_id.in_(participant_ids))
    ).one()
    sleep_index = _canonical_sleep_index(
        db, participant_ids, start_date=date.min, end_date=date.max
    )
    sleep_dates = [item.end_local_date for item in sleep_index]
    raw_first_candidates = [value for value in (partition_first_date, *sleep_dates) if value]
    raw_last_candidates = [value for value in (partition_last_date, *sleep_dates) if value]
    return (
        daily_first_date,
        daily_last_date,
        min(raw_first_candidates) if raw_first_candidates else None,
        max(raw_last_candidates) if raw_last_candidates else None,
    )


def participant_date_coverage(
    db: OrmSession,
    user: User,
    participant_id: uuid.UUID,
    *,
    start_date: date,
    end_date: date,
    study_id: uuid.UUID | None = None,
) -> tuple[MetricDateAvailability, ...]:
    """Return one authorized participant's explicit daily/raw availability cells."""

    _validate_date_range(start_date, end_date, maximum_days=MAX_DAILY_RANGE_DAYS)
    _authorize_read_scope(db, user, participant_id, study_id=study_id)
    calendar_days = (end_date - start_date).days + 1
    metrics = tuple(MetricName)
    if calendar_days * len(metrics) > MAX_COHORT_DATE_COVERAGE_CELLS:
        raise ResearchLimitError("The requested date-coverage range exceeds its limit.")
    records = {
        (local_date, metric): (raw_partition_id is not None, provenance.value)
        for local_date, metric, raw_partition_id, provenance in db.execute(
            select(
                CurrentDailySummary.local_date,
                CurrentDailySummary.metric,
                CurrentDatasetPartition.id,
                DailySummaryRevision.provenance,
            )
            .join(
                DailySummaryRevision,
                DailySummaryRevision.id == CurrentDailySummary.summary_revision_id,
            )
            .outerjoin(
                CurrentDatasetPartition,
                (CurrentDatasetPartition.participant_id == CurrentDailySummary.participant_id)
                & (CurrentDatasetPartition.local_date == CurrentDailySummary.local_date)
                & (CurrentDatasetPartition.metric == CurrentDailySummary.metric),
            )
            .where(
                CurrentDailySummary.participant_id == participant_id,
                CurrentDailySummary.local_date.between(start_date, end_date),
            )
        )
    }
    sleep_sessions_by_date: dict[date, int] = {}
    for item in _canonical_sleep_index(
        db, (participant_id,), start_date=start_date, end_date=end_date
    ):
        sleep_sessions_by_date[item.end_local_date] = (
            sleep_sessions_by_date.get(item.end_local_date, 0) + 1
        )
    rows: list[MetricDateAvailability] = []
    for offset in range(calendar_days):
        local_date = start_date + timedelta(days=offset)
        for metric in metrics:
            record = records.get((local_date, metric))
            session_count = (
                sleep_sessions_by_date.get(local_date) if metric == MetricName.SLEEP else None
            )
            rows.append(
                MetricDateAvailability(
                    local_date=local_date,
                    metric=metric,
                    daily_available=record is not None,
                    raw_detail_available=(
                        session_count is not None
                        if metric == MetricName.SLEEP
                        else record is not None and record[0]
                    ),
                    raw_detail_session_count=session_count,
                    provenance=record[1] if record is not None else None,
                )
            )
    return tuple(rows)


def available_raw_detail_dates(
    db: OrmSession,
    user: User,
    participant_id: uuid.UUID,
    *,
    metric: MetricName,
    start_date: date,
    end_date: date,
    study_id: uuid.UUID | None = None,
) -> list[date]:
    _validate_date_range(start_date, end_date, maximum_days=MAX_DETAIL_RANGE_DAYS)
    _authorize_read_scope(db, user, participant_id, study_id=study_id)
    if metric == MetricName.SLEEP:
        return sorted(
            {
                item.end_local_date
                for item in _canonical_sleep_index(
                    db, (participant_id,), start_date=start_date, end_date=end_date
                )
            }
        )
    return list(
        db.scalars(
            select(CurrentDatasetPartition.local_date)
            .where(
                CurrentDatasetPartition.participant_id == participant_id,
                CurrentDatasetPartition.metric == PartitionMetric(metric.value),
                CurrentDatasetPartition.local_date.between(start_date, end_date),
            )
            .order_by(CurrentDatasetPartition.local_date)
        )
    )


def _canonical_sleep_index(
    db: OrmSession,
    participant_ids: tuple[uuid.UUID, ...],
    *,
    start_date: date,
    end_date: date,
):
    try:
        return select_current_sleep_session_index_range(
            db,
            participant_ids,
            start_date,
            end_date,
            limit=MAX_SLEEP_INDEX_ROWS,
        )
    except PublicationValidationError as error:
        raise ResearchLimitError(
            "The selected sleep availability range exceeds its limit."
        ) from error


def intraday_steps(
    db: OrmSession,
    storage: PrivateStorage,
    user: User,
    participant_id: uuid.UUID,
    *,
    local_date: date,
    study_id: uuid.UUID | None = None,
) -> IntradayStepsSeries:
    _authorize_read_scope(db, user, participant_id, study_id=study_id)
    selection = select_current_dataset(db, participant_id, PartitionMetric.STEPS, local_date)
    if selection is None:
        return IntradayStepsSeries((), 0, "no stored source-resolution observations", None)
    rows = sorted(
        storage.read_steps(selection.partition.relative_path),
        key=lambda row: row.start_time_utc,
    )
    original_count = len(rows)
    if original_count <= MAX_INTRADAY_POINTS:
        displayed = tuple(
            IntradaySteps(
                start_time_utc=row.start_time_utc,
                end_time_utc=row.end_time_utc,
                start_offset_seconds=row.start_offset_seconds,
                end_offset_seconds=row.end_offset_seconds,
                count=row.count,
            )
            for row in rows
        )
        aggregation = "canonical stored step intervals"
    else:
        displayed = _aggregate_steps(rows)
        aggregation = (
            "sum of contiguous ordered canonical step intervals in bounded chart buckets; "
            "source-resolution exports retain every stored row"
        )
    return IntradayStepsSeries(
        rows=displayed,
        original_observation_count=original_count,
        aggregation=aggregation,
        provenance=selection.summary.provenance.value,
    )


def intraday_heart_rate(
    db: OrmSession,
    storage: PrivateStorage,
    user: User,
    participant_id: uuid.UUID,
    *,
    local_date: date,
    study_id: uuid.UUID | None = None,
) -> IntradayHeartRateSeries:
    _authorize_read_scope(db, user, participant_id, study_id=study_id)
    selection = select_current_dataset(db, participant_id, PartitionMetric.HEART_RATE, local_date)
    if selection is None:
        return IntradayHeartRateSeries((), 0, "no stored source-resolution observations", None)
    rows = sorted(
        storage.read_heart_rate(selection.partition.relative_path),
        key=lambda row: row.sample_time_utc,
    )
    original_count = len(rows)
    if original_count <= MAX_INTRADAY_POINTS:
        displayed = tuple(
            IntradayHeartRate(
                sample_time_utc=row.sample_time_utc,
                offset_seconds=row.offset_seconds,
                beats_per_minute=Decimal(row.beats_per_minute),
            )
            for row in rows
        )
        aggregation = "canonical stored heart-rate samples; not resting heart rate"
    else:
        displayed = _aggregate_heart_rate(rows)
        aggregation = (
            "arithmetic mean of contiguous ordered observed heart-rate samples in bounded chart "
            "buckets; not resting heart rate; source-resolution exports retain every stored row"
        )
    return IntradayHeartRateSeries(
        rows=displayed,
        original_observation_count=original_count,
        aggregation=aggregation,
        provenance=selection.summary.provenance.value,
    )


def sleep_sessions(
    db: OrmSession,
    user: User,
    participant_id: uuid.UUID,
    *,
    start_date: date,
    end_date: date,
    study_id: uuid.UUID | None = None,
) -> list[SleepSessionDetail]:
    """Return canonical sessions and immutable stage payloads by local end date."""

    _validate_date_range(start_date, end_date, maximum_days=MAX_DAILY_RANGE_DAYS)
    _authorize_read_scope(db, user, participant_id, study_id=study_id)
    try:
        selections = select_current_sleep_sessions_range(db, participant_id, start_date, end_date)
    except PublicationValidationError as error:
        raise ResearchLimitError("The selected sleep range exceeds the session limit.") from error
    try:
        lineage_metadata = resolve_source_lineage_metadata(
            db,
            [
                (
                    selection.input_lineage,
                    selection.session.raw_contribution_id,
                    selection.session.provenance,
                )
                for selection in selections
            ],
        )
    except PublicationValidationError as error:
        raise ResearchLimitError(
            "The selected sleep range has an invalid immutable input lineage."
        ) from error
    return [
        SleepSessionDetail(
            session_revision_id=selection.session.id,
            contributing_revision_ids=selection.contributing_revision_ids,
            end_local_date=selection.session.end_local_date,
            start_time_utc=selection.session.start_time_utc,
            end_time_utc=selection.session.end_time_utc,
            start_offset_seconds=selection.session.start_offset_seconds,
            end_offset_seconds=selection.session.end_offset_seconds,
            sleep_type=selection.session.sleep_type.value,
            processed=selection.session.processed,
            stages_status=selection.session.stages_status.value,
            asleep_minutes=sleep_minutes(selection.session),
            provenance=selection.session.provenance.value,
            synthetic=(
                True
                if lineage.synthetic_status == "synthetic"
                else False
                if lineage.synthetic_status == "non_synthetic"
                else None
            ),
            synthetic_status=lineage.synthetic_status,
            stages=tuple(
                SleepStageDetail(
                    position=stage.position,
                    start_time_utc=stage.start_time_utc,
                    end_time_utc=stage.end_time_utc,
                    start_offset_seconds=stage.start_offset_seconds,
                    end_offset_seconds=stage.end_offset_seconds,
                    stage_type=stage.stage_type,
                )
                for stage in sorted(selection.session.stages, key=lambda item: item.position)
            ),
        )
        for selection, lineage in zip(selections, lineage_metadata, strict=True)
    ]


def require_participants_authorized_in_study(
    db: OrmSession,
    user: User,
    study_id: uuid.UUID,
    participant_ids: tuple[uuid.UUID, ...],
) -> list[ResearchParticipant]:
    """Authorize a bounded cohort with one membership check and one cohort query."""

    require_research_study(db, user, study_id)
    if not participant_ids:
        raise ResearchLimitError("At least one participant must be selected.")
    if len(participant_ids) > MAX_COMPARISON_PARTICIPANTS:
        raise ResearchLimitError("The participant selection exceeds the cohort limit.")
    if len(set(participant_ids)) != len(participant_ids):
        raise ResearchLimitError("Participants must be selected only once.")
    rows = list(
        db.scalars(
            _authorized_participants_statement(study_id).where(Participant.id.in_(participant_ids))
        )
    )
    if len(rows) != len(participant_ids):
        raise AccessDenied("Every selected participant must have active sharing in this study.")
    by_id = {row.id: row for row in rows}
    return [
        ResearchParticipant(
            id=participant_id,
            participant_code=by_id[participant_id].participant_code,
        )
        for participant_id in participant_ids
    ]


def _authorized_participants_statement(study_id: uuid.UUID):
    latest_revision = (
        select(func.max(ConsentRecord.revision))
        .where(ConsentRecord.enrollment_id == Enrollment.id)
        .correlate(Enrollment)
        .scalar_subquery()
    )
    return (
        select(Participant)
        .join(Enrollment, Enrollment.participant_id == Participant.id)
        .join(Study, Study.id == Enrollment.study_id)
        .join(
            ConsentRecord,
            (ConsentRecord.enrollment_id == Enrollment.id)
            & (ConsentRecord.revision == latest_revision),
        )
        .where(
            Enrollment.study_id == study_id,
            Enrollment.status == EnrollmentStatus.ACTIVE,
            Enrollment.is_eligible.is_(True),
            Enrollment.sharing_enabled.is_(True),
            ConsentRecord.status == ConsentStatus.GRANTED,
            or_(
                Study.consent_version.is_(None),
                and_(
                    ConsentRecord.document_version == Study.consent_version,
                    ConsentRecord.document_text == Study.consent_text,
                ),
            ),
        )
    )


def _authorize_read_scope(
    db: OrmSession,
    user: User,
    participant_id: uuid.UUID,
    *,
    study_id: uuid.UUID | None,
) -> Literal["patient", "researcher"]:
    if study_id is not None:
        # A research request is always an explicit study grant.  Patient
        # ownership must never satisfy this branch because a hybrid account can
        # own a participant enrolled in a different study or with sharing paused.
        require_participants_authorized_in_study(db, user, study_id, (participant_id,))
        return "researcher"
    participant = db.get(Participant, participant_id)
    if participant is None or participant.user_id != user.id:
        raise AccessDenied("The current patient can only read their own data.")
    return "patient"


def _validate_date_range(start_date: date, end_date: date, *, maximum_days: int) -> None:
    if end_date < start_date:
        raise ResearchLimitError("end_date must be on or after start_date.")
    if (end_date - start_date).days + 1 > maximum_days:
        raise ResearchLimitError("The requested local-date range exceeds the supported limit.")


def _aggregate_steps(rows) -> tuple[IntradaySteps, ...]:
    bucket_size = math.ceil(len(rows) / MAX_INTRADAY_POINTS)
    result: list[IntradaySteps] = []
    for offset in range(0, len(rows), bucket_size):
        bucket = rows[offset : offset + bucket_size]
        result.append(
            IntradaySteps(
                start_time_utc=bucket[0].start_time_utc,
                end_time_utc=bucket[-1].end_time_utc,
                start_offset_seconds=bucket[0].start_offset_seconds,
                end_offset_seconds=bucket[-1].end_offset_seconds,
                count=sum(row.count for row in bucket),
            )
        )
    return tuple(result)


def _aggregate_heart_rate(rows) -> tuple[IntradayHeartRate, ...]:
    bucket_size = math.ceil(len(rows) / MAX_INTRADAY_POINTS)
    result: list[IntradayHeartRate] = []
    for offset in range(0, len(rows), bucket_size):
        bucket = rows[offset : offset + bucket_size]
        result.append(
            IntradayHeartRate(
                sample_time_utc=bucket[0].sample_time_utc,
                offset_seconds=bucket[0].offset_seconds,
                beats_per_minute=Decimal(sum(row.beats_per_minute for row in bucket))
                / Decimal(len(bucket)),
            )
        )
    return tuple(result)
