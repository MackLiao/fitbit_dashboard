from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.jobs import claim_next_job, create_import_job, create_source_sync_job
from app.models import (
    ConsentRecord,
    ConsentStatus,
    ContributionKind,
    CurrentDailySummary,
    CurrentDatasetPartition,
    CurrentObservationIdentity,
    CurrentSleepSession,
    DailySummaryRevision,
    DatasetPartition,
    Enrollment,
    EnrollmentStatus,
    JobStatus,
    MetricName,
    PartitionMetric,
    ProvenanceKind,
    RawContribution,
    SleepSessionRevision,
    SleepStageRevision,
    SourceConnection,
    SourceConnectionStatus,
    SourceProvider,
    Study,
    User,
)
from app.normalization import (
    QUALITY_CONFLICT,
    HeartRateSample,
    NormalizedContribution,
    SleepSession,
    SleepStage,
    StepInterval,
)
from app.publication import (
    PublicationAuthorizationError,
    PublicationValidationError,
    _measurement_digest,
    _sleep_digest,
    assert_collection_authorized,
    publish_contribution,
    resolve_source_lineage_metadata,
    select_current_dataset,
    select_current_sleep_sessions,
)
from app.storage import PrivateStorage

from .conftest import create_participant, create_study, create_user


def _raw(session, participant_id, storage: PrivateStorage, digest_seed: str) -> RawContribution:
    stored = storage.write_raw(digest_seed.encode(), suffix=".zip")
    contribution = RawContribution(
        participant_id=participant_id,
        kind=ContributionKind.UPLOAD,
        content_digest=stored.content_digest,
        relative_path=stored.relative_path,
        source_label="fixture",
        parser_version="fitbit-research-export/v1",
        is_synthetic=True,
    )
    session.add(contribution)
    session.flush()
    return contribution


def _claim(session, participant_id, storage: PrivateStorage, seed: str):
    raw = _raw(session, participant_id, storage, seed)
    job = create_import_job(session, participant_id, raw, requested_by_user_id=None)
    session.flush()
    claim = claim_next_job(session, now=datetime.now(UTC))
    assert claim is not None
    assert claim.job_id == job.id
    return claim


def test_source_lineage_does_not_infer_real_data_from_provider_provenance(app) -> None:
    """A future provider must persist a content classification before it is exposed."""

    with app.state.session_factory() as session:
        with pytest.raises(PublicationValidationError, match="requires raw contribution"):
            resolve_source_lineage_metadata(
                session,
                [((), None, ProvenanceKind.GOOGLE_HEALTH)],
            )


def _step(
    local_day: date,
    *,
    key: str = "walk",
    revision: int = 1,
    count: int = 0,
    start_hour: int = 16,
    start_minute: int = 0,
    source: str = "fixture-a",
) -> StepInterval:
    start = datetime(
        local_day.year, local_day.month, local_day.day, start_hour, start_minute, tzinfo=UTC
    )
    return StepInterval(
        start_time_utc=start,
        end_time_utc=start + timedelta(minutes=30),
        start_offset_seconds=0,
        end_offset_seconds=0,
        local_date=local_day,
        count=count,
        source_key=key,
        source_revision=revision,
        source_origin=source,
    )


def _hr(
    local_day: date,
    *,
    key: str = "hr",
    bpm: int = 70,
    minute: int = 5,
    revision: int = 1,
    source: str = "fixture-a",
) -> HeartRateSample:
    sample = datetime(local_day.year, local_day.month, local_day.day, 16, minute, tzinfo=UTC)
    return HeartRateSample(
        sample_time_utc=sample,
        offset_seconds=0,
        local_date=local_day,
        beats_per_minute=bpm,
        source_key=key,
        source_revision=revision,
        source_origin=source,
    )


def _sleep(
    end_day: date,
    *,
    key: str = "sleep",
    revision: int = 1,
    stage_type: str = "light",
    source: str = "fixture-a",
    summary: dict[str, int] | None = None,
    processed: bool = True,
    stages_status: str = "available",
    sleep_type: str = "stages",
) -> SleepSession:
    end = datetime(end_day.year, end_day.month, end_day.day, 7, tzinfo=UTC)
    start = end - timedelta(hours=8)
    return SleepSession(
        start_time_utc=start,
        end_time_utc=end,
        start_offset_seconds=0,
        end_offset_seconds=0,
        end_local_date=end_day,
        sleep_type=sleep_type,
        processed=processed,
        stages_status=stages_status,
        source_key=key,
        source_revision=revision,
        source_origin=source,
        stages=(
            SleepStage(
                start_time_utc=start,
                end_time_utc=end,
                start_offset_seconds=0,
                end_offset_seconds=0,
                stage_type=stage_type,
            ),
        )
        if stages_status == "available"
        else (),
        summary=summary,
    )


def _contribution(
    *,
    steps: tuple[StepInterval, ...] = (),
    heart_rate: tuple[HeartRateSample, ...] = (),
    sleep: tuple[SleepSession, ...] = (),
) -> NormalizedContribution:
    return NormalizedContribution(
        source_label="fixture-a", steps=steps, heart_rate=heart_rate, sleep_sessions=sleep
    )


def test_publication_keeps_zero_distinct_from_missing_and_duplicate_content_is_idempotent(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "PUBLIC")
        user = create_user(session, "publication@example.test")
        participant, _ = create_participant(session, user, study, code="P-PUBLIC")
        first = _claim(session, participant.id, storage, "first")
        report = publish_contribution(
            session,
            storage,
            first,
            _contribution(
                steps=(_step(day),),
                heart_rate=(_hr(day, bpm=60), _hr(day, key="hr2", bpm=80, minute=20)),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()
        assert report.published_partitions == 2

    with app.state.session_factory() as session:
        steps = select_current_dataset(session, participant.id, PartitionMetric.STEPS, day)
        hr = select_current_dataset(session, participant.id, PartitionMetric.HEART_RATE, day)
        assert steps is not None and hr is not None
        assert steps.summary.value_integer == 0
        assert steps.summary.observed_count == 1
        assert hr.summary.value_decimal == 70
        assert (
            session.scalar(
                select(CurrentDailySummary).where(
                    CurrentDailySummary.participant_id == participant.id,
                    CurrentDailySummary.metric == MetricName.SLEEP,
                    CurrentDailySummary.local_date == day,
                )
            )
            is None
        )
    with app.state.session_factory() as session:
        duplicate = _claim(session, participant.id, storage, "same-measurements-new-archive")
        report = publish_contribution(
            session,
            storage,
            duplicate,
            _contribution(
                steps=(_step(day),),
                heart_rate=(_hr(day, bpm=60), _hr(day, key="hr2", bpm=80, minute=20)),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()
        assert report.published_partitions == 0
        assert duplicate.job.status == JobStatus.SUCCEEDED


def test_overlap_reconciliation_deduplicates_equivalent_rows_but_rejects_ambiguous_partial_steps(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "OVERLAP")
        user = create_user(session, "overlap@example.test")
        participant, _ = create_participant(session, user, study, code="P-OVERLAP")
        first = _claim(session, participant.id, storage, "overlap-first")
        publish_contribution(
            session,
            storage,
            first,
            _contribution(steps=(_step(day, count=100, key="device-a", source="source-a"),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        equivalent = _claim(session, participant.id, storage, "overlap-equivalent")
        report = publish_contribution(
            session,
            storage,
            equivalent,
            _contribution(steps=(_step(day, count=100, key="device-b", source="source-b"),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()
        assert report.published_partitions == 1

    with app.state.session_factory() as session:
        exact_conflict = _claim(session, participant.id, storage, "overlap-exact-conflict")
        report = publish_contribution(
            session,
            storage,
            exact_conflict,
            _contribution(
                steps=(
                    _step(day, count=200, key="same-interval-different-count", source="source-d"),
                )
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()
        assert report.published_partitions == 1

    with app.state.session_factory() as session:
        conflicting = _claim(session, participant.id, storage, "overlap-partial-conflict")
        with pytest.raises(PublicationValidationError, match="ambiguous partial overlap"):
            publish_contribution(
                session,
                storage,
                conflicting,
                _contribution(
                    steps=(
                        _step(
                            day,
                            count=25,
                            key="partially-overlapping",
                            start_hour=16,
                            start_minute=15,
                            source="source-c",
                        ),
                    )
                ),
                provenance=ProvenanceKind.UPLOAD,
            )
        session.rollback()

    with app.state.session_factory() as session:
        selected = select_current_dataset(session, participant.id, PartitionMetric.STEPS, day)
        assert selected is not None
        assert selected.partition.row_count == 1
        # Exact cross-source conflicts choose the lexicographically smallest
        # semantic digest, rather than trusting either source label or summing.
        assert selected.summary.value_integer == 200
        assert selected.summary.conflict_count == 1


def test_newer_source_revision_moves_steps_and_sleep_current_pointers_across_dates(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    old_day = date(2026, 3, 8)
    new_day = date(2026, 3, 9)
    with app.state.session_factory() as session:
        study = create_study(session, "MOVE")
        user = create_user(session, "move@example.test")
        participant, _ = create_participant(session, user, study, code="P-MOVE")
        initial = _claim(session, participant.id, storage, "move-first")
        publish_contribution(
            session,
            storage,
            initial,
            _contribution(steps=(_step(old_day),), sleep=(_sleep(old_day),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        replacement = _claim(session, participant.id, storage, "move-second")
        publish_contribution(
            session,
            storage,
            replacement,
            _contribution(
                steps=(_step(new_day, revision=2),),
                sleep=(_sleep(new_day, revision=2, stage_type="deep"),),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        assert (
            select_current_dataset(session, participant.id, PartitionMetric.STEPS, old_day) is None
        )
        moved_steps = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, new_day
        )
        assert moved_steps is not None
        assert moved_steps.summary.value_integer == 0
        assert (
            session.scalar(
                select(CurrentDailySummary).where(
                    CurrentDailySummary.participant_id == participant.id,
                    CurrentDailySummary.metric == MetricName.SLEEP,
                    CurrentDailySummary.local_date == old_day,
                )
            )
            is None
        )
        new_sleep_summary = session.scalar(
            select(CurrentDailySummary).where(
                CurrentDailySummary.participant_id == participant.id,
                CurrentDailySummary.metric == MetricName.SLEEP,
                CurrentDailySummary.local_date == new_day,
            )
        )
        assert new_sleep_summary is not None
        current_sleep = session.scalar(
            select(CurrentSleepSession).where(CurrentSleepSession.participant_id == participant.id)
        )
        assert current_sleep is not None
        current_revision = session.get(SleepSessionRevision, current_sleep.session_revision_id)
        assert current_revision is not None
        current_stage = session.scalar(
            select(SleepStageRevision).where(
                SleepStageRevision.session_revision_id == current_revision.id
            )
        )
        assert current_stage is not None and current_stage.stage_type == "deep"
        assert (
            session.scalar(
                select(func.count())
                .select_from(SleepSessionRevision)
                .where(SleepSessionRevision.participant_id == participant.id)
            )
            == 2
        )


def test_cross_source_metric_candidates_survive_canonical_source_moves(app, tmp_path) -> None:
    """The current-source index retains every source observation, not only its display winner."""

    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    moved_day = day + timedelta(days=10)
    with app.state.session_factory() as session:
        study = create_study(session, "SOURCE-SNAPSHOTS")
        user = create_user(session, "source-snapshots@example.test")
        participant, _ = create_participant(session, user, study, code="P-SOURCE-SNAPSHOTS")
        initial = _claim(session, participant.id, storage, "source-snapshots-initial")
        publish_contribution(
            session,
            storage,
            initial,
            _contribution(
                steps=(
                    _step(day, key="step-a", source="source-a", count=100),
                    _step(day, key="step-b", source="source-b", count=100),
                ),
                heart_rate=(
                    _hr(day, key="hr-a", source="source-a", bpm=70),
                    _hr(day, key="hr-b", source="source-b", bpm=70),
                ),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        # A deterministic source winner is currently visible, while its peer
        # remains an indexed raw candidate with its own typed snapshot location.
        identities = list(
            session.scalars(
                select(CurrentObservationIdentity).where(
                    CurrentObservationIdentity.participant_id == participant.id
                )
            )
        )
        assert len(identities) == 4
        assert all(identity.source_snapshot_id is not None for identity in identities)

        displayed_steps = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, day
        )
        displayed_heart_rate = select_current_dataset(
            session, participant.id, PartitionMetric.HEART_RATE, day
        )
        assert displayed_steps is not None and displayed_heart_rate is not None
        step_winner_key = storage.read_steps(displayed_steps.partition.relative_path)[0].source_key
        heart_rate_winner_key = storage.read_heart_rate(
            displayed_heart_rate.partition.relative_path
        )[0].source_key
        assert step_winner_key in {"step-a", "step-b"}
        assert heart_rate_winner_key in {"hr-a", "hr-b"}

        replacement = _claim(session, participant.id, storage, "source-snapshots-moved")
        publish_contribution(
            session,
            storage,
            replacement,
            _contribution(
                steps=(
                    _step(
                        moved_day,
                        key=step_winner_key,
                        source="source-a" if step_winner_key == "step-a" else "source-b",
                        count=100,
                        revision=2,
                    ),
                ),
                heart_rate=(
                    _hr(
                        moved_day,
                        key=heart_rate_winner_key,
                        source=("source-a" if heart_rate_winner_key == "hr-a" else "source-b"),
                        bpm=70,
                        revision=2,
                    ),
                ),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        old_steps = select_current_dataset(session, participant.id, PartitionMetric.STEPS, day)
        old_heart_rate = select_current_dataset(
            session, participant.id, PartitionMetric.HEART_RATE, day
        )
        assert old_steps is not None and old_steps.summary.value_integer == 100
        assert old_heart_rate is not None and old_heart_rate.summary.value_decimal == 70
        assert select_current_dataset(session, participant.id, PartitionMetric.STEPS, moved_day)
        assert select_current_dataset(
            session, participant.id, PartitionMetric.HEART_RATE, moved_day
        )


def test_read_context_keeps_cross_date_step_and_heart_rate_peers_suppressed(app, tmp_path) -> None:
    """A write-window edge must not republish a loser without its canonical peer."""

    storage = PrivateStorage(tmp_path)
    trigger_day = date(2026, 3, 8)
    east_day = date(2026, 3, 13)
    west_day = date(2026, 3, 11)
    instant = datetime(2026, 3, 12, 6, tzinfo=UTC)

    for count in range(1, 100):
        east_step = replace(
            _step(east_day, key="cross-date-step", source="east-step", count=count),
            start_time_utc=instant,
            end_time_utc=instant + timedelta(minutes=30),
            start_offset_seconds=64_800,
            end_offset_seconds=64_800,
        )
        west_step = replace(
            east_step,
            source_origin="west-step",
            local_date=west_day,
            start_offset_seconds=-64_800,
            end_offset_seconds=-64_800,
        )
        if _measurement_digest(east_step) < _measurement_digest(west_step):
            break
    else:  # pragma: no cover - a SHA ordering failure would make the fixture invalid.
        raise AssertionError("could not construct a canonical east step")

    for bpm in range(60, 160):
        east_heart_rate = replace(
            _hr(east_day, key="cross-date-hr", source="east-hr", bpm=bpm),
            sample_time_utc=instant,
            offset_seconds=64_800,
        )
        west_heart_rate = replace(
            east_heart_rate,
            source_origin="west-hr",
            local_date=west_day,
            offset_seconds=-64_800,
        )
        if _measurement_digest(east_heart_rate) < _measurement_digest(west_heart_rate):
            break
    else:  # pragma: no cover - a SHA ordering failure would make the fixture invalid.
        raise AssertionError("could not construct a canonical east heart-rate sample")

    with app.state.session_factory() as session:
        study = create_study(session, "SOURCE-WINDOW")
        user = create_user(session, "source-window@example.test")
        participant, _ = create_participant(session, user, study, code="P-SOURCE-WINDOW")
        initial = _claim(session, participant.id, storage, "source-window-initial")
        publish_contribution(
            session,
            storage,
            initial,
            _contribution(
                steps=(east_step, west_step),
                heart_rate=(east_heart_rate, west_heart_rate),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        east_steps = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, east_day
        )
        east_heart_rate = select_current_dataset(
            session, participant.id, PartitionMetric.HEART_RATE, east_day
        )
        assert east_steps is not None and east_heart_rate is not None
        east_steps_partition_id = east_steps.partition.id
        east_heart_rate_partition_id = east_heart_rate.partition.id
        assert (
            select_current_dataset(session, participant.id, PartitionMetric.STEPS, west_day) is None
        )
        assert (
            select_current_dataset(session, participant.id, PartitionMetric.HEART_RATE, west_day)
            is None
        )
        west_step_identity = session.scalar(
            select(CurrentObservationIdentity).where(
                CurrentObservationIdentity.participant_id == participant.id,
                CurrentObservationIdentity.metric == PartitionMetric.STEPS,
                CurrentObservationIdentity.source_key == "cross-date-step",
                CurrentObservationIdentity.local_date == west_day,
            )
        )
        west_heart_rate_identity = session.scalar(
            select(CurrentObservationIdentity).where(
                CurrentObservationIdentity.participant_id == participant.id,
                CurrentObservationIdentity.metric == PartitionMetric.HEART_RATE,
                CurrentObservationIdentity.source_key == "cross-date-hr",
                CurrentObservationIdentity.local_date == west_day,
            )
        )
        assert west_step_identity is not None
        assert west_heart_rate_identity is not None
        assert west_step_identity.partition_id == east_steps.partition.id
        assert west_heart_rate_identity.partition_id == east_heart_rate.partition.id
        unrelated = _claim(session, participant.id, storage, "source-window-unrelated")
        publish_contribution(
            session,
            storage,
            unrelated,
            _contribution(
                steps=(_step(trigger_day, key="unrelated-step", source="unrelated", count=5),),
                heart_rate=(
                    _hr(trigger_day, key="unrelated-heart-rate", source="unrelated", bpm=72),
                ),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        east_steps = select_current_dataset(
            session, participant.id, PartitionMetric.STEPS, east_day
        )
        east_heart_rate = select_current_dataset(
            session, participant.id, PartitionMetric.HEART_RATE, east_day
        )
        assert east_steps is not None and east_heart_rate is not None
        assert east_steps.partition.id == east_steps_partition_id
        assert east_heart_rate.partition.id == east_heart_rate_partition_id
        west_step_identity = session.scalar(
            select(CurrentObservationIdentity).where(
                CurrentObservationIdentity.participant_id == participant.id,
                CurrentObservationIdentity.metric == PartitionMetric.STEPS,
                CurrentObservationIdentity.source_key == "cross-date-step",
                CurrentObservationIdentity.local_date == west_day,
            )
        )
        west_heart_rate_identity = session.scalar(
            select(CurrentObservationIdentity).where(
                CurrentObservationIdentity.participant_id == participant.id,
                CurrentObservationIdentity.metric == PartitionMetric.HEART_RATE,
                CurrentObservationIdentity.source_key == "cross-date-hr",
                CurrentObservationIdentity.local_date == west_day,
            )
        )
        assert west_step_identity is not None
        assert west_heart_rate_identity is not None
        assert west_step_identity.partition_id == east_steps.partition.id
        assert west_heart_rate_identity.partition_id == east_heart_rate.partition.id
        assert (
            select_current_dataset(session, participant.id, PartitionMetric.STEPS, west_day) is None
        )
        assert (
            select_current_dataset(session, participant.id, PartitionMetric.HEART_RATE, west_day)
            is None
        )


@pytest.mark.parametrize(
    ("first_index", "second_index"),
    [(0, -1), (-1, 0)],
    ids=("existing-wins", "incoming-wins"),
)
def test_same_revision_conflict_keeps_winner_flags_and_input_lineage(
    app, tmp_path, first_index, second_index
) -> None:
    """A source-key conflict remains visible in either arrival order."""

    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    steps = sorted(
        (_step(day, key="same-step", count=count) for count in range(1, 20)),
        key=_measurement_digest,
    )
    heart_rate = sorted(
        (_hr(day, key="same-heart-rate", bpm=bpm) for bpm in range(60, 100)),
        key=_measurement_digest,
    )
    sleep = sorted(
        (
            _sleep(day, key="same-sleep", summary={"asleep_minutes": asleep_minutes})
            for asleep_minutes in range(400, 440)
        ),
        key=_sleep_digest,
    )
    first_step, second_step = steps[first_index], steps[second_index]
    first_heart_rate, second_heart_rate = heart_rate[first_index], heart_rate[second_index]
    first_sleep, second_sleep = sleep[first_index], sleep[second_index]
    expected_step, expected_heart_rate, expected_sleep = steps[0], heart_rate[0], sleep[0]

    with app.state.session_factory() as session:
        study = create_study(session, "SAME-REVISION-CONFLICT")
        user = create_user(session, "same-revision-conflict@example.test")
        participant, _ = create_participant(session, user, study, code="P-SAME-REVISION-CONFLICT")
        first = _claim(session, participant.id, storage, "same-revision-first")
        publish_contribution(
            session,
            storage,
            first,
            _contribution(
                steps=(first_step,),
                heart_rate=(first_heart_rate,),
                sleep=(first_sleep,),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        first_raw_id = first.job.raw_contribution_id
        session.commit()

    with app.state.session_factory() as session:
        second = _claim(session, participant.id, storage, "same-revision-second")
        publish_contribution(
            session,
            storage,
            second,
            _contribution(
                # Each metric also sees the same-key/equal-revision disagreement
                # within one contribution before it meets the existing winner.
                steps=(first_step, second_step),
                heart_rate=(first_heart_rate, second_heart_rate),
                sleep=(first_sleep, second_sleep),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        second_raw_id = second.job.raw_contribution_id
        session.commit()

    with app.state.session_factory() as session:
        selected_steps = select_current_dataset(session, participant.id, PartitionMetric.STEPS, day)
        selected_heart_rate = select_current_dataset(
            session, participant.id, PartitionMetric.HEART_RATE, day
        )
        assert selected_steps is not None and selected_heart_rate is not None
        assert selected_steps.summary.value_integer == expected_step.count
        assert selected_heart_rate.summary.value_decimal == Decimal(
            expected_heart_rate.beats_per_minute
        )
        assert selected_steps.summary.conflict_count == 1
        assert selected_heart_rate.summary.conflict_count == 1
        step_row = storage.read_steps(selected_steps.partition.relative_path)[0]
        heart_rate_row = storage.read_heart_rate(selected_heart_rate.partition.relative_path)[0]
        assert step_row.quality_flags & QUALITY_CONFLICT
        assert heart_rate_row.quality_flags & QUALITY_CONFLICT
        expected_lineage = {
            (ProvenanceKind.UPLOAD.value, str(first_raw_id)),
            (ProvenanceKind.UPLOAD.value, str(second_raw_id)),
        }
        assert set(step_row.input_lineage) == expected_lineage
        assert set(heart_rate_row.input_lineage) == expected_lineage

        selected_sleep = select_current_sleep_sessions(session, participant.id, day)
        assert len(selected_sleep) == 1
        assert selected_sleep[0].session.summary == expected_sleep.summary
        assert selected_sleep[0].conflict is True
        assert set(selected_sleep[0].input_lineage) == expected_lineage
        sleep_summary = session.scalar(
            select(DailySummaryRevision)
            .join(
                CurrentDailySummary,
                CurrentDailySummary.summary_revision_id == DailySummaryRevision.id,
            )
            .where(
                CurrentDailySummary.participant_id == participant.id,
                DailySummaryRevision.metric == MetricName.SLEEP,
                DailySummaryRevision.local_date == day,
            )
        )
        assert sleep_summary is not None
        assert sleep_summary.value_decimal == Decimal(expected_sleep.summary["asleep_minutes"])
        assert sleep_summary.conflict_count == 1
        revisions = list(
            session.scalars(
                select(SleepSessionRevision)
                .where(
                    SleepSessionRevision.participant_id == participant.id,
                    SleepSessionRevision.source_key == "same-sleep",
                )
                .order_by(SleepSessionRevision.revision)
            )
        )
        assert len(revisions) == 2
        assert revisions[0].quality_flags == 0
        assert revisions[1].quality_flags & QUALITY_CONFLICT
        assert revisions[1].summary == expected_sleep.summary


@pytest.mark.parametrize(
    ("metric", "factory", "value_name", "first_value"),
    [
        (PartitionMetric.STEPS, _step, "count", 33),
        (PartitionMetric.HEART_RATE, _hr, "bpm", 31),
    ],
)
def test_three_cross_source_conflicts_link_every_current_identity(
    app, tmp_path, metric, factory, value_name, first_value
) -> None:
    """A later canonical winner must retain all previously collapsed source links."""

    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    rows = tuple(
        factory(
            day,
            source=f"three-source-{index}",
            key=f"three-source-{metric.value}-{index}",
            **{value_name: first_value + index},
        )
        for index in range(3)
    )
    with app.state.session_factory() as session:
        study = create_study(session, f"THREE-SOURCE-{metric.value.upper()}")
        user = create_user(session, f"three-source-{metric.value}@example.test")
        participant, _ = create_participant(
            session, user, study, code=f"P-THREE-SOURCE-{metric.value.upper()}"
        )
        claim = _claim(session, participant.id, storage, f"three-source-{metric.value}")
        publish_contribution(
            session,
            storage,
            claim,
            _contribution(**{metric.value: rows}),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        selected = select_current_dataset(session, participant.id, metric, day)
        assert selected is not None
        identities = list(
            session.scalars(
                select(CurrentObservationIdentity).where(
                    CurrentObservationIdentity.participant_id == participant.id,
                    CurrentObservationIdentity.metric == metric,
                )
            )
        )
        assert len(identities) == 3
        assert all(identity.partition_id == selected.partition.id for identity in identities)
        if metric == PartitionMetric.STEPS:
            canonical = storage.read_steps(selected.partition.relative_path)
        else:
            canonical = storage.read_heart_rate(selected.partition.relative_path)
        assert len(canonical) == 1
        assert len(canonical[0].lineage) == 3


def test_cross_source_conflict_loser_is_indexed_before_its_winner_moves(app, tmp_path) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    moved_day = day + timedelta(days=10)
    with app.state.session_factory() as session:
        study = create_study(session, "SOURCE-CONFLICT")
        user = create_user(session, "source-conflict@example.test")
        participant, _ = create_participant(session, user, study, code="P-SOURCE-CONFLICT")
        first = _claim(session, participant.id, storage, "source-conflict-first")
        publish_contribution(
            session,
            storage,
            first,
            _contribution(
                steps=(
                    _step(day, key="winner", source="source-a", count=100),
                    _step(day, key="loser", source="source-b", count=200),
                ),
                heart_rate=(
                    _hr(day, key="hr-winner", source="source-a", bpm=70),
                    _hr(day, key="hr-loser", source="source-b", bpm=80),
                ),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        loser = session.scalar(
            select(CurrentObservationIdentity).where(
                CurrentObservationIdentity.participant_id == participant.id,
                CurrentObservationIdentity.source_key == "loser",
            )
        )
        assert loser is not None and loser.source_snapshot_id is not None
        heart_rate_loser = session.scalar(
            select(CurrentObservationIdentity).where(
                CurrentObservationIdentity.participant_id == participant.id,
                CurrentObservationIdentity.source_key == "hr-loser",
            )
        )
        assert heart_rate_loser is not None and heart_rate_loser.source_snapshot_id is not None
        displayed = select_current_dataset(session, participant.id, PartitionMetric.STEPS, day)
        displayed_heart_rate = select_current_dataset(
            session, participant.id, PartitionMetric.HEART_RATE, day
        )
        assert displayed is not None and displayed_heart_rate is not None
        winner = storage.read_steps(displayed.partition.relative_path)[0]
        heart_rate_winner = storage.read_heart_rate(displayed_heart_rate.partition.relative_path)[0]
        assert winner.source_key in {"winner", "loser"}
        assert heart_rate_winner.source_key in {"hr-winner", "hr-loser"}
        remaining_count = 200 if winner.source_key == "winner" else 100
        remaining_bpm = 80 if heart_rate_winner.source_key == "hr-winner" else 70
        second = _claim(session, participant.id, storage, "source-conflict-moved")
        publish_contribution(
            session,
            storage,
            second,
            _contribution(
                steps=(
                    _step(
                        moved_day,
                        key=winner.source_key,
                        source="source-a" if winner.source_key == "winner" else "source-b",
                        count=winner.count,
                        revision=2,
                    ),
                ),
                heart_rate=(
                    _hr(
                        moved_day,
                        key=heart_rate_winner.source_key,
                        source=(
                            "source-a"
                            if heart_rate_winner.source_key == "hr-winner"
                            else "source-b"
                        ),
                        bpm=heart_rate_winner.beats_per_minute,
                        revision=2,
                    ),
                ),
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        old = select_current_dataset(session, participant.id, PartitionMetric.STEPS, day)
        old_heart_rate = select_current_dataset(
            session, participant.id, PartitionMetric.HEART_RATE, day
        )
        assert old is not None and old.summary.value_integer == remaining_count
        assert old_heart_rate is not None and old_heart_rate.summary.value_decimal == remaining_bpm


def test_publication_rechecks_user_authorization_before_current_pointers_change(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "REVOKE")
        user = create_user(session, "revoked@example.test")
        participant, _ = create_participant(session, user, study, code="P-REVOKE")
        claim = _claim(session, participant.id, storage, "revoked")
        user.is_active = False
        session.flush()
        with pytest.raises(PublicationAuthorizationError, match="active"):
            publish_contribution(
                session,
                storage,
                claim,
                _contribution(steps=(_step(day),)),
                provenance=ProvenanceKind.UPLOAD,
            )
        session.rollback()

    with app.state.session_factory() as session:
        assert select_current_dataset(session, participant.id, PartitionMetric.STEPS, day) is None


def test_long_lived_session_refreshes_user_study_and_source_before_publication(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "STALE-AUTH")
        user = create_user(session, "stale-auth@example.test")
        participant, _ = create_participant(session, user, study, code="P-STALE-AUTH")
        raw = _raw(session, participant.id, storage, "stale-auth-upload")
        upload_job = create_import_job(session, participant.id, raw, requested_by_user_id=user.id)
        source = SourceConnection(
            participant_id=participant.id,
            provider=SourceProvider.MOCK,
            status=SourceConnectionStatus.ACTIVE,
        )
        session.add(source)
        session.flush()
        source_job = create_source_sync_job(session, participant.id, source.id)
        user_id = user.id
        study_id = study.id
        source_id = source.id
        session.commit()

    with app.state.session_factory() as long_lived:
        # Scoped sessions use expire_on_commit=False, so these intentionally
        # cached objects prove publication's explicit fresh-lock reads.
        assert long_lived.get(User, user_id) is not None
        assert long_lived.get(Study, study_id) is not None
        assert long_lived.get(SourceConnection, source_id) is not None
        upload_claim = claim_next_job(long_lived, now=datetime.now(UTC))
        assert upload_claim is not None and upload_claim.job_id == upload_job.id
        long_lived.commit()

        with app.state.session_factory() as changed:
            changed_user = changed.get(User, user_id)
            assert changed_user is not None
            changed_user.is_active = False
            changed.commit()
        with pytest.raises(PublicationAuthorizationError, match="no longer active"):
            publish_contribution(
                long_lived,
                storage,
                upload_claim,
                _contribution(steps=(_step(day),)),
                provenance=ProvenanceKind.UPLOAD,
            )
        long_lived.rollback()

        with app.state.session_factory() as changed:
            changed_user = changed.get(User, user_id)
            changed_study = changed.get(Study, study_id)
            assert changed_user is not None and changed_study is not None
            changed_user.is_active = True
            changed_study.is_active = False
            changed.commit()
        with pytest.raises(PublicationAuthorizationError, match="active eligible"):
            publish_contribution(
                long_lived,
                storage,
                upload_claim,
                _contribution(steps=(_step(day),)),
                provenance=ProvenanceKind.UPLOAD,
            )
        long_lived.rollback()

        with app.state.session_factory() as changed:
            changed_study = changed.get(Study, study_id)
            assert changed_study is not None
            changed_study.is_active = True
            changed.commit()
        source_claim = claim_next_job(long_lived, now=datetime.now(UTC))
        assert source_claim is not None and source_claim.job_id == source_job.id
        long_lived.commit()
        with app.state.session_factory() as changed:
            changed_source = changed.get(SourceConnection, source_id)
            assert changed_source is not None
            changed_source.status = SourceConnectionStatus.DISCONNECTED
            changed.commit()
        with pytest.raises(
            PublicationAuthorizationError, match="source connection is disconnected"
        ):
            publish_contribution(
                long_lived,
                storage,
                source_claim,
                _contribution(),
                provenance=ProvenanceKind.MOCK,
            )
        long_lived.rollback()


def test_collection_keeps_running_while_another_active_study_consent_remains(app) -> None:
    with app.state.session_factory() as session:
        first_study = create_study(session, "COLLECTION-ONE")
        second_study = create_study(session, "COLLECTION-TWO")
        user = create_user(session, "collection-multi@example.test")
        participant, first = create_participant(
            session, user, first_study, code="P-COLLECTION-MULTI"
        )
        second = Enrollment(
            participant_id=participant.id,
            study_id=second_study.id,
            status=EnrollmentStatus.ACTIVE,
            is_eligible=True,
            sharing_enabled=True,
        )
        session.add(second)
        session.flush()
        session.add(
            ConsentRecord(
                enrollment_id=second.id,
                revision=1,
                document_version="demo-nonproduction-v1",
                status=ConsentStatus.GRANTED,
            )
        )
        session.flush()
        assert assert_collection_authorized(session, participant.id).id == participant.id

        first.status = EnrollmentStatus.WITHDRAWN
        first.sharing_enabled = False
        first.withdrawn_at = datetime.now(UTC)
        session.add(
            ConsentRecord(
                enrollment_id=first.id,
                revision=2,
                document_version="demo-nonproduction-v1",
                status=ConsentStatus.WITHDRAWN,
            )
        )
        session.flush()
        assert assert_collection_authorized(session, participant.id).id == participant.id

        second.status = EnrollmentStatus.WITHDRAWN
        second.sharing_enabled = False
        second.withdrawn_at = datetime.now(UTC)
        session.add(
            ConsentRecord(
                enrollment_id=second.id,
                revision=2,
                document_version="demo-nonproduction-v1",
                status=ConsentStatus.WITHDRAWN,
            )
        )
        session.flush()
        with pytest.raises(PublicationAuthorizationError, match="active eligible"):
            assert_collection_authorized(session, participant.id)


def test_current_dataset_selection_never_combines_pointers_from_different_revisions(
    app, tmp_path
) -> None:
    """The reusable selection boundary must require summary.partition_id == partition.id."""

    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "SNAPSHOT")
        user = create_user(session, "snapshot@example.test")
        participant, _ = create_participant(session, user, study, code="P-SNAPSHOT")
        initial = _claim(session, participant.id, storage, "snapshot-first")
        publish_contribution(
            session,
            storage,
            initial,
            _contribution(steps=(_step(day, count=10),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        replacement = _claim(session, participant.id, storage, "snapshot-second")
        publish_contribution(
            session,
            storage,
            replacement,
            _contribution(steps=(_step(day, count=20, revision=2),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        current_partition = session.scalar(
            select(CurrentDatasetPartition).where(
                CurrentDatasetPartition.participant_id == participant.id,
                CurrentDatasetPartition.metric == PartitionMetric.STEPS,
                CurrentDatasetPartition.local_date == day,
            )
        )
        old_summary = session.scalar(
            select(DailySummaryRevision).where(
                DailySummaryRevision.participant_id == participant.id,
                DailySummaryRevision.metric == MetricName.STEPS,
                DailySummaryRevision.local_date == day,
                DailySummaryRevision.revision == 1,
            )
        )
        summary_pointer = session.scalar(
            select(CurrentDailySummary).where(
                CurrentDailySummary.participant_id == participant.id,
                CurrentDailySummary.metric == MetricName.STEPS,
                CurrentDailySummary.local_date == day,
            )
        )
        assert current_partition is not None
        assert old_summary is not None
        assert summary_pointer is not None
        assert old_summary.partition_id != current_partition.partition_id

        # This models a concurrent pointer transition observed between two separate reads.
        # The selection helper must return neither half rather than mix revisions.
        summary_pointer.summary_revision_id = old_summary.id
        session.flush()
        assert select_current_dataset(session, participant.id, PartitionMetric.STEPS, day) is None


def test_publication_rejects_a_daily_step_total_that_would_overflow_persisted_storage(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "OVERFLOW")
        user = create_user(session, "overflow@example.test")
        participant, _ = create_participant(session, user, study, code="P-OVERFLOW")
        claim = _claim(session, participant.id, storage, "overflow")
        with pytest.raises(PublicationValidationError, match="exceed signed 64-bit"):
            publish_contribution(
                session,
                storage,
                claim,
                _contribution(
                    steps=(
                        _step(day, key="first", count=(1 << 63) - 1, start_hour=10),
                        _step(day, key="second", count=1, start_hour=11),
                    )
                ),
                provenance=ProvenanceKind.UPLOAD,
            )
        session.rollback()

    with app.state.session_factory() as session:
        assert select_current_dataset(session, participant.id, PartitionMetric.STEPS, day) is None


def test_rebuilt_partition_and_summary_keep_server_derived_mixed_input_lineage(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "MIXED-PROVENANCE")
        user = create_user(session, "mixed-provenance@example.test")
        participant, _ = create_participant(session, user, study, code="P-MIXED-PROVENANCE")
        upload_claim = _claim(session, participant.id, storage, "mixed-upload")
        upload_raw_id = upload_claim.job.raw_contribution_id
        assert upload_raw_id is not None
        publish_contribution(
            session,
            storage,
            upload_claim,
            _contribution(
                steps=(
                    _step(
                        day,
                        key="uploaded-step",
                        count=10,
                        start_hour=10,
                        source="untrusted-archive-label",
                    ),
                )
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        mock_claim = _claim(session, participant.id, storage, "mixed-mock")
        mock_raw_id = mock_claim.job.raw_contribution_id
        assert mock_raw_id is not None
        publish_contribution(
            session,
            storage,
            mock_claim,
            _contribution(
                steps=(
                    _step(
                        day,
                        key="mock-step",
                        count=20,
                        start_hour=12,
                        source="fieldwork-mock",
                    ),
                )
            ),
            provenance=ProvenanceKind.MOCK,
        )
        session.commit()

    with app.state.session_factory() as session:
        selected = select_current_dataset(session, participant.id, PartitionMetric.STEPS, day)
        assert selected is not None
        partition = session.get(DatasetPartition, selected.partition.id)
        assert partition is not None
        assert partition.provenance == ProvenanceKind.MIXED
        assert partition.raw_contribution_id is None
        assert selected.summary.provenance == ProvenanceKind.MIXED
        expected_inputs = {
            ("upload", str(upload_raw_id)),
            ("mock", str(mock_raw_id)),
        }
        assert {
            (item["provenance"], item["raw_contribution_id"]) for item in partition.input_lineage
        } == expected_inputs
        assert {
            (item["provenance"], item["raw_contribution_id"])
            for item in selected.summary.input_lineage
        } == expected_inputs
        rows = storage.read_steps(partition.relative_path)
        assert {input_item for row in rows for input_item in row.input_lineage} == expected_inputs


def test_sleep_uses_minutes_canonicalizes_cross_source_duplicates_and_keeps_pending_unknown(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    pending_day = day + timedelta(days=1)
    with app.state.session_factory() as session:
        study = create_study(session, "SLEEP-CANONICAL")
        user = create_user(session, "sleep-canonical@example.test")
        participant, _ = create_participant(session, user, study, code="P-SLEEP-CANONICAL")
        upload = _claim(session, participant.id, storage, "sleep-upload")
        publish_contribution(
            session,
            storage,
            upload,
            _contribution(sleep=(_sleep(day, key="upload", source="archive-source"),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        mock = _claim(session, participant.id, storage, "sleep-mock")
        publish_contribution(
            session,
            storage,
            mock,
            _contribution(sleep=(_sleep(day, key="mock", source="fieldwork-mock"),)),
            provenance=ProvenanceKind.MOCK,
        )
        conflict = _claim(session, participant.id, storage, "sleep-conflict")
        publish_contribution(
            session,
            storage,
            conflict,
            _contribution(
                sleep=(
                    _sleep(day, key="different-stages", source="other-source", stage_type="deep"),
                )
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        pending = _claim(session, participant.id, storage, "sleep-pending")
        publish_contribution(
            session,
            storage,
            pending,
            _contribution(
                sleep=(
                    _sleep(
                        pending_day,
                        key="pending",
                        source="archive-source",
                        processed=False,
                        stages_status="pending",
                    ),
                )
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        canonical = select_current_sleep_sessions(session, participant.id, day)
        assert len(canonical) == 1
        assert len(canonical[0].contributing_revision_ids) == 3
        assert canonical[0].conflict is True
        summary = session.scalar(
            select(DailySummaryRevision)
            .join(
                CurrentDailySummary,
                CurrentDailySummary.summary_revision_id == DailySummaryRevision.id,
            )
            .where(
                CurrentDailySummary.participant_id == participant.id,
                DailySummaryRevision.metric == MetricName.SLEEP,
                DailySummaryRevision.local_date == day,
            )
        )
        assert summary is not None
        assert summary.value_integer is None
        assert summary.value_decimal == Decimal("480.0000")
        assert summary.observed_count == 1
        assert summary.conflict_count == 1
        assert summary.provenance == ProvenanceKind.MIXED
        pending_summary = session.scalar(
            select(DailySummaryRevision)
            .join(
                CurrentDailySummary,
                CurrentDailySummary.summary_revision_id == DailySummaryRevision.id,
            )
            .where(
                CurrentDailySummary.participant_id == participant.id,
                DailySummaryRevision.metric == MetricName.SLEEP,
                DailySummaryRevision.local_date == pending_day,
            )
        )
        assert pending_summary is not None
        assert pending_summary.value_decimal is None
        assert pending_summary.observed_count == 1


def test_sleep_rejects_partial_overlap_and_prefers_explicit_asleep_minutes(app, tmp_path) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "SLEEP-MINUTES")
        user = create_user(session, "sleep-minutes@example.test")
        participant, _ = create_participant(session, user, study, code="P-SLEEP-MINUTES")
        first = _claim(session, participant.id, storage, "sleep-minutes")
        original = _sleep(
            day,
            key="source-summary",
            source="archive-source",
            summary={"asleep_minutes": 321},
            sleep_type="classic",
            stages_status="unavailable",
        )
        publish_contribution(
            session,
            storage,
            first,
            _contribution(sleep=(original,)),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        partial = _claim(session, participant.id, storage, "sleep-partial")
        shifted_start = original.start_time_utc - timedelta(minutes=15)
        shifted_end = original.end_time_utc - timedelta(minutes=15)
        partial_session = replace(
            original,
            source_key="partial",
            source_origin="other-source",
            start_time_utc=shifted_start,
            end_time_utc=shifted_end,
            sleep_type="stages",
            processed=True,
            stages_status="available",
            stages=(
                SleepStage(
                    start_time_utc=shifted_start,
                    end_time_utc=shifted_end,
                    start_offset_seconds=0,
                    end_offset_seconds=0,
                    stage_type="light",
                ),
            ),
            summary=None,
        )
        with pytest.raises(
            PublicationValidationError, match="sleep sessions contain an ambiguous partial overlap"
        ):
            publish_contribution(
                session,
                storage,
                partial,
                _contribution(sleep=(partial_session,)),
                provenance=ProvenanceKind.UPLOAD,
            )
        session.rollback()

    with app.state.session_factory() as session:
        summary = session.scalar(
            select(DailySummaryRevision)
            .join(
                CurrentDailySummary,
                CurrentDailySummary.summary_revision_id == DailySummaryRevision.id,
            )
            .where(
                CurrentDailySummary.participant_id == participant.id,
                DailySummaryRevision.metric == MetricName.SLEEP,
                DailySummaryRevision.local_date == day,
            )
        )
        assert summary is not None
        assert summary.value_decimal == Decimal("321.0000")


def test_equivalent_sleep_with_different_end_local_dates_is_canonicalized_once(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    west_day = date(2026, 3, 8)
    east_day = west_day + timedelta(days=1)
    with app.state.session_factory() as session:
        study = create_study(session, "SLEEP-OFFSETS")
        user = create_user(session, "sleep-offsets@example.test")
        participant, _ = create_participant(session, user, study, code="P-SLEEP-OFFSETS")
        west = _sleep(west_day, key="west", source="source-west")
        west_claim = _claim(session, participant.id, storage, "sleep-west")
        publish_contribution(
            session,
            storage,
            west_claim,
            _contribution(sleep=(west,)),
            provenance=ProvenanceKind.UPLOAD,
        )
        east = replace(
            west,
            source_key="east",
            source_origin="source-east",
            start_offset_seconds=64_800,
            end_offset_seconds=64_800,
            end_local_date=east_day,
            stages=(
                SleepStage(
                    start_time_utc=west.start_time_utc,
                    end_time_utc=west.end_time_utc,
                    start_offset_seconds=64_800,
                    end_offset_seconds=64_800,
                    stage_type="light",
                ),
            ),
        )
        east_claim = _claim(session, participant.id, storage, "sleep-east")
        publish_contribution(
            session,
            storage,
            east_claim,
            _contribution(sleep=(east,)),
            provenance=ProvenanceKind.MOCK,
        )
        session.commit()

    with app.state.session_factory() as session:
        canonical_count = len(
            select_current_sleep_sessions(session, participant.id, west_day)
        ) + len(select_current_sleep_sessions(session, participant.id, east_day))
        assert canonical_count == 1
        summaries = list(
            session.scalars(
                select(DailySummaryRevision)
                .join(
                    CurrentDailySummary,
                    CurrentDailySummary.summary_revision_id == DailySummaryRevision.id,
                )
                .where(
                    CurrentDailySummary.participant_id == participant.id,
                    DailySummaryRevision.metric == MetricName.SLEEP,
                    DailySummaryRevision.local_date.in_([west_day, east_day]),
                )
            )
        )
        assert len(summaries) == 1
        assert summaries[0].observed_count == 1
        assert summaries[0].value_decimal == Decimal("480.0000")
        assert summaries[0].provenance == ProvenanceKind.MIXED
        assert summaries[0].conflict_count == 0


def test_moved_canonical_sleep_rebuilds_the_former_peer_local_date(app, tmp_path) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    peer_day = day - timedelta(days=1)
    moved_day = day + timedelta(days=10)
    with app.state.session_factory() as session:
        study = create_study(session, "SLEEP-PEER-MOVE")
        user = create_user(session, "sleep-peer-move@example.test")
        participant, _ = create_participant(session, user, study, code="P-SLEEP-PEER-MOVE")
        first = _claim(session, participant.id, storage, "sleep-peer-a")
        source_a = _sleep(day, key="source-a", source="source-a")
        publish_contribution(
            session,
            storage,
            first,
            _contribution(sleep=(source_a,)),
            provenance=ProvenanceKind.MOCK,
        )
        second = _claim(session, participant.id, storage, "sleep-peer-b")
        source_b = replace(
            _sleep(day, key="source-b", source="source-b"),
            start_offset_seconds=-28_800,
            end_offset_seconds=-28_800,
            end_local_date=peer_day,
            stages=(
                SleepStage(
                    start_time_utc=source_a.start_time_utc,
                    end_time_utc=source_a.end_time_utc,
                    start_offset_seconds=-28_800,
                    end_offset_seconds=-28_800,
                    stage_type="light",
                ),
            ),
        )
        publish_contribution(
            session,
            storage,
            second,
            _contribution(sleep=(source_b,)),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        assert len(select_current_sleep_sessions(session, participant.id, day)) == 1
        assert not select_current_sleep_sessions(session, participant.id, peer_day)
        moved = _claim(session, participant.id, storage, "sleep-peer-a-moved")
        publish_contribution(
            session,
            storage,
            moved,
            _contribution(
                sleep=(_sleep(moved_day, key="source-a", source="source-a", revision=2),)
            ),
            provenance=ProvenanceKind.MOCK,
        )
        session.commit()

    with app.state.session_factory() as session:
        assert len(select_current_sleep_sessions(session, participant.id, peer_day)) == 1
        summary = session.scalar(
            select(CurrentDailySummary).where(
                CurrentDailySummary.participant_id == participant.id,
                CurrentDailySummary.metric == MetricName.SLEEP,
                CurrentDailySummary.local_date == peer_day,
            )
        )
        assert summary is not None


def test_current_sleep_selector_never_canonicalizes_another_participants_session(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    day = date(2026, 3, 8)
    with app.state.session_factory() as session:
        study = create_study(session, "SLEEP-ISOLATION")
        first_user = create_user(session, "first-sleep-isolation@example.test")
        first_participant, _ = create_participant(
            session, first_user, study, code="P-SLEEP-ISOLATION-1"
        )
        second_user = create_user(session, "second-sleep-isolation@example.test")
        second_participant, _ = create_participant(
            session, second_user, study, code="P-SLEEP-ISOLATION-2"
        )
        first_claim = _claim(session, first_participant.id, storage, "sleep-isolation-first")
        publish_contribution(
            session,
            storage,
            first_claim,
            _contribution(sleep=(_sleep(day, key="first", source="first-source"),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        second_claim = _claim(session, second_participant.id, storage, "sleep-isolation-second")
        publish_contribution(
            session,
            storage,
            second_claim,
            _contribution(sleep=(_sleep(day, key="second", source="second-source"),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        selected = select_current_sleep_sessions(session, first_participant.id, day)
        assert len(selected) == 1
        assert selected[0].session.participant_id == first_participant.id
        assert len(selected[0].contributing_revision_ids) == 1


def test_bounded_cross_date_reconciliation_detects_far_offset_equivalence_and_long_overlap(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    first_local_day = date(2026, 3, 8)
    far_local_day = date(2026, 3, 10)

    def interval(
        start: datetime,
        end: datetime,
        offset: int,
        *,
        key: str,
        source: str,
    ) -> StepInterval:
        return StepInterval(
            start_time_utc=start,
            end_time_utc=end,
            start_offset_seconds=offset,
            end_offset_seconds=offset,
            local_date=(start + timedelta(seconds=offset)).date(),
            count=10,
            source_key=key,
            source_revision=1,
            source_origin=source,
        )

    with app.state.session_factory() as session:
        study = create_study(session, "BOUNDED-OVERLAP")
        user = create_user(session, "bounded-overlap@example.test")
        participant, _ = create_participant(session, user, study, code="P-BOUNDED-OVERLAP")
        first = _claim(session, participant.id, storage, "far-offset-first")
        exact_start = datetime(2026, 3, 9, 6, tzinfo=UTC)
        exact_end = exact_start + timedelta(hours=1)
        publish_contribution(
            session,
            storage,
            first,
            _contribution(
                steps=(
                    interval(
                        exact_start,
                        exact_end,
                        -64_800,
                        key="west-offset",
                        source="source-west",
                    ),
                )
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        second = _claim(session, participant.id, storage, "far-offset-second")
        report = publish_contribution(
            session,
            storage,
            second,
            _contribution(
                steps=(
                    interval(
                        exact_start,
                        exact_end,
                        64_800,
                        key="east-offset",
                        source="source-east",
                    ),
                )
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()
        assert report.deduplicated_observations == 1

    with app.state.session_factory() as session:
        current_dates = list(
            session.scalars(
                select(CurrentDatasetPartition.local_date).where(
                    CurrentDatasetPartition.participant_id == participant.id,
                    CurrentDatasetPartition.metric == PartitionMetric.STEPS,
                )
            )
        )
        assert len(current_dates) == 1
        assert current_dates[0] in {first_local_day, far_local_day}

        long_user = create_user(session, "long-overlap@example.test")
        long_participant, _ = create_participant(session, long_user, study, code="P-LONG-OVERLAP")
        long_claim = _claim(session, long_participant.id, storage, "long-overlap")
        long_start = datetime(2026, 3, 8, 18, tzinfo=UTC)
        long_end = long_start + timedelta(hours=36)
        # This record is valid at -18h and ends just after a +18h one-hour
        # interval on a local date two days later.
        publish_contribution(
            session,
            storage,
            long_claim,
            _contribution(
                steps=(
                    interval(
                        long_start,
                        long_end,
                        -64_800,
                        key="long-west",
                        source="source-long-west",
                    ),
                )
            ),
            provenance=ProvenanceKind.UPLOAD,
        )
        session.commit()

    with app.state.session_factory() as session:
        partial_claim = _claim(session, long_participant.id, storage, "long-partial")
        partial_start = datetime(2026, 3, 10, 5, 30, tzinfo=UTC)
        partial_end = partial_start + timedelta(hours=1)
        with pytest.raises(PublicationValidationError, match="ambiguous partial overlap"):
            publish_contribution(
                session,
                storage,
                partial_claim,
                _contribution(
                    steps=(
                        interval(
                            partial_start,
                            partial_end,
                            64_800,
                            key="long-east-partial",
                            source="source-long-east",
                        ),
                    )
                ),
                provenance=ProvenanceKind.UPLOAD,
            )
        session.rollback()
