from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select

from app.demo import DEMO_HISTORY_START, seed_demo
from app.models import (
    CurrentDailySummary,
    CurrentDatasetPartition,
    CurrentSleepSession,
    DemoSeedMarker,
    Enrollment,
    EnrollmentStatus,
    MetricName,
    Participant,
    SleepStageRevision,
    Study,
    User,
)


def _demo_settings(app, storage_root):
    return app.state.settings.model_copy(
        update={"demo_mode": True, "private_storage_root": storage_root}
    )


def test_small_demo_seed_is_idempotent_and_preserves_user_decisions(app, tmp_path) -> None:
    settings = _demo_settings(app, tmp_path)
    first = seed_demo(settings, participant_count=2, raw_participant_count=1, raw_window_days=2)
    assert first.primary_participants == 2
    assert first.secondary_fixture_participants == 1
    assert first.daily_summary_rows_seeded > 6_000
    assert first.raw_windows_seeded == 1

    with app.state.session_factory() as db:
        study = db.scalar(select(Study).where(Study.code == "DEMO"))
        patient = db.scalar(select(User).where(User.email == "patient@example.test"))
        assert study is not None and patient is not None
        participant = db.scalar(select(Participant).where(Participant.user_id == patient.id))
        assert participant is not None and participant.participant_code == "P-DEMO-001"
        enrollment = db.scalar(
            select(Enrollment).where(
                Enrollment.participant_id == participant.id,
                Enrollment.study_id == study.id,
            )
        )
        assert enrollment is not None
        marker = db.scalar(
            select(DemoSeedMarker).where(DemoSeedMarker.participant_id == participant.id)
        )
        assert marker is not None and marker.daily_seed_state == "seeded"
        current = db.scalar(
            select(CurrentDailySummary).where(
                CurrentDailySummary.participant_id == participant.id,
                CurrentDailySummary.local_date == DEMO_HISTORY_START,
                CurrentDailySummary.metric == MetricName.STEPS,
            )
        )
        assert current is not None
        db.delete(current)
        enrollment.sharing_enabled = False
        enrollment.status = EnrollmentStatus.WITHDRAWN
        enrollment.withdrawn_at = datetime.now(UTC)
        db.commit()

    second = seed_demo(settings, participant_count=2, raw_participant_count=1, raw_window_days=2)
    assert second.daily_summary_rows_seeded == 0
    assert second.raw_windows_seeded == 0
    with app.state.session_factory() as db:
        study = db.scalar(select(Study).where(Study.code == "DEMO"))
        patient = db.scalar(select(User).where(User.email == "patient@example.test"))
        assert study is not None and patient is not None
        participant = db.scalar(select(Participant).where(Participant.user_id == patient.id))
        assert participant is not None
        enrollment = db.scalar(
            select(Enrollment).where(
                Enrollment.participant_id == participant.id,
                Enrollment.study_id == study.id,
            )
        )
        assert enrollment is not None
        assert enrollment.status == EnrollmentStatus.WITHDRAWN
        assert enrollment.sharing_enabled is False
        assert (
            db.scalar(
                select(CurrentDailySummary).where(
                    CurrentDailySummary.participant_id == participant.id,
                    CurrentDailySummary.local_date == DEMO_HISTORY_START,
                    CurrentDailySummary.metric == MetricName.STEPS,
                )
            )
            is None
        )


def test_full_demo_seed_has_100_primary_participants_and_real_raw_windows(app, tmp_path) -> None:
    report = seed_demo(_demo_settings(app, tmp_path))
    assert report.primary_participants == 100
    assert report.secondary_fixture_participants == 1
    assert report.calendar_days == 1_096
    assert report.daily_summary_rows_seeded > 320_000
    assert report.raw_windows_seeded == 5

    with app.state.session_factory() as db:
        primary = db.scalar(select(Study).where(Study.code == "DEMO"))
        assert primary is not None
        primary_ids = select(Enrollment.participant_id).where(Enrollment.study_id == primary.id)
        enrollment_count = db.scalar(
            select(func.count()).select_from(Enrollment).where(Enrollment.study_id == primary.id)
        )
        assert enrollment_count == 100
        assert (
            db.scalar(
                select(func.count())
                .select_from(CurrentDailySummary)
                .where(CurrentDailySummary.participant_id.in_(primary_ids))
            )
            > 320_000
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(CurrentDatasetPartition)
                .where(CurrentDatasetPartition.participant_id.in_(primary_ids))
            )
            > 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(CurrentSleepSession)
                .where(CurrentSleepSession.participant_id.in_(primary_ids))
            )
            > 0
        )
        assert db.scalar(select(func.count()).select_from(SleepStageRevision)) > 0
        assert db.scalar(select(func.count()).select_from(DemoSeedMarker)) == 100
        assert report.raw_observation_rows > 5 * 7 * (40 + 120)
