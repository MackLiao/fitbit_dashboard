from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

import app.research as research_module
from app.access import AccessDenied
from app.models import (
    CurrentSleepSession,
    EnrollmentStatus,
    MetricName,
    ProvenanceKind,
    SleepSessionRevision,
    SleepStageRevision,
    SleepStagesStatus,
    SleepType,
)
from app.publication import publish_contribution, publish_demo_daily_summary
from app.research import (
    available_date_range,
    available_raw_detail_dates,
    cohort_available_date_range,
    cohort_coverage,
    cohort_date_coverage,
    daily_trends,
    descriptive_comparison,
    list_research_participants,
    list_research_studies,
    metric_coverage,
    sleep_sessions,
)
from app.storage import PrivateStorage

from .conftest import create_participant, create_study, create_user, grant_admin, grant_researcher
from .test_publication import _claim, _contribution, _sleep, _step


def test_research_directory_requires_the_chosen_active_study_and_hides_identity_fields(app) -> None:
    with app.state.session_factory() as db:
        primary = create_study(db, "QUERY")
        other = create_study(db, "OTHER")
        researcher = create_user(db, "researcher-query@example.test")
        patient = create_user(db, "patient-query@example.test")
        admin = create_user(db, "admin-query@example.test")
        grant_researcher(db, researcher, primary)
        grant_admin(db, admin)
        participant, enrollment = create_participant(db, patient, primary, code="P-QUERY")
        enrollment_id = enrollment.id
        create_participant(db, create_user(db, "other-patient@example.test"), other, code="P-OTHER")
        db.commit()

    with app.state.session_factory() as db:
        studies = list_research_studies(db, researcher)
        assert [(study.code, study.id) for study in studies] == [("QUERY", primary.id)]
        directory = list_research_participants(db, researcher, primary.id)
        assert [entry.participant_code for entry in directory] == ["P-QUERY"]
        assert not hasattr(directory[0], "email")
        assert not hasattr(directory[0], "user_id")
        with pytest.raises(AccessDenied):
            list_research_participants(db, researcher, other.id)
        with pytest.raises(AccessDenied):
            list_research_participants(db, admin, primary.id)
        db.commit()

    with app.state.session_factory() as db:
        enrollment = db.get(type(enrollment), enrollment_id)
        assert enrollment is not None
        enrollment.sharing_enabled = False
        db.commit()

    with app.state.session_factory() as db:
        assert list_research_participants(db, researcher, primary.id) == []


def test_daily_trends_keeps_missing_absent_and_patient_reads_survive_study_withdrawal(app) -> None:
    first = date(2024, 2, 28)
    second = date(2024, 2, 29)
    with app.state.session_factory() as db:
        study = create_study(db, "TRENDS")
        researcher = create_user(db, "researcher-trends@example.test")
        patient = create_user(db, "patient-trends@example.test")
        grant_researcher(db, researcher, study)
        participant, enrollment = create_participant(db, patient, study, code="P-TRENDS")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, first, value_integer=0, observed_count=1
        )
        publish_demo_daily_summary(
            db,
            participant.id,
            MetricName.HEART_RATE,
            second,
            value_decimal=Decimal("72.5"),
            observed_count=2,
        )
        db.commit()

    with app.state.session_factory() as db:
        rows = daily_trends(
            db,
            researcher,
            participant.id,
            start_date=first,
            end_date=second,
            study_id=study.id,
        )
        assert [(row.local_date, row.metric) for row in rows] == [
            (first, MetricName.STEPS),
            (second, MetricName.HEART_RATE),
        ]
        assert rows[0].value_integer == 0 and rows[0].value_decimal is None
        assert rows[1].value_integer is None and rows[1].value_decimal == Decimal("72.5000")
        db.commit()

    with app.state.session_factory() as db:
        enrollment = db.get(type(enrollment), enrollment.id)
        assert enrollment is not None
        enrollment.status = EnrollmentStatus.WITHDRAWN
        enrollment.withdrawn_at = datetime.now(UTC)
        db.commit()

    with app.state.session_factory() as db:
        with pytest.raises(AccessDenied):
            daily_trends(
                db,
                researcher,
                participant.id,
                start_date=first,
                end_date=second,
                study_id=study.id,
            )
        assert (
            len(
                daily_trends(
                    db,
                    patient,
                    participant.id,
                    start_date=first,
                    end_date=second,
                )
            )
            == 2
        )


def test_research_scope_never_falls_back_to_patient_ownership(app) -> None:
    local_day = date(2025, 1, 3)
    with app.state.session_factory() as db:
        selected = create_study(db, "STRICTSCOPE")
        wrong = create_study(db, "STRICTSCOPEOTHER")
        hybrid = create_user(db, "hybrid-scope@example.test")
        participant, enrollment = create_participant(db, hybrid, selected, code="P-STRICT-SCOPE")
        grant_researcher(db, hybrid, selected)
        grant_researcher(db, hybrid, wrong)
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=5, observed_count=1
        )
        enrollment_id = enrollment.id
        db.commit()

    with app.state.session_factory() as db:
        with pytest.raises(AccessDenied):
            daily_trends(
                db,
                hybrid,
                participant.id,
                start_date=local_day,
                end_date=local_day,
                study_id=wrong.id,
            )
        assert daily_trends(
            db,
            hybrid,
            participant.id,
            start_date=local_day,
            end_date=local_day,
        )
        enrollment = db.get(type(enrollment), enrollment_id)
        assert enrollment is not None
        enrollment.sharing_enabled = False
        db.commit()

    with app.state.session_factory() as db:
        with pytest.raises(AccessDenied):
            daily_trends(
                db,
                hybrid,
                participant.id,
                start_date=local_day,
                end_date=local_day,
                study_id=selected.id,
            )
        enrollment = db.get(type(enrollment), enrollment_id)
        assert enrollment is not None
        enrollment.sharing_enabled = True
        enrollment.status = EnrollmentStatus.WITHDRAWN
        enrollment.withdrawn_at = datetime.now(UTC)
        db.commit()

    with app.state.session_factory() as db:
        with pytest.raises(AccessDenied):
            daily_trends(
                db,
                hybrid,
                participant.id,
                start_date=local_day,
                end_date=local_day,
                study_id=selected.id,
            )


def test_cohort_coverage_reads_authorized_participants_in_one_study_scope(app) -> None:
    local_day = date(2024, 2, 29)
    with app.state.session_factory() as db:
        study = create_study(db, "COHORT")
        other = create_study(db, "COHORTOTHER")
        researcher = create_user(db, "researcher-cohort@example.test")
        grant_researcher(db, researcher, study)
        first, _ = create_participant(
            db, create_user(db, "patient-cohort-one@example.test"), study, code="P-COHORT-1"
        )
        second, _ = create_participant(
            db, create_user(db, "patient-cohort-two@example.test"), study, code="P-COHORT-2"
        )
        outside, _ = create_participant(
            db, create_user(db, "patient-cohort-other@example.test"), other, code="P-COHORT-X"
        )
        for participant in (first, second):
            publish_demo_daily_summary(
                db,
                participant.id,
                MetricName.STEPS,
                local_day,
                value_integer=10,
                observed_count=1,
            )
        db.commit()

    with app.state.session_factory() as db:
        coverage = cohort_coverage(
            db,
            researcher,
            study.id,
            participant_ids=(second.id, first.id),
            start_date=local_day,
            end_date=local_day,
        )
        assert [item.participant_code for item in coverage] == ["P-COHORT-2", "P-COHORT-1"]
        assert [item.coverage[0].available_days for item in coverage] == [1, 1]
        with pytest.raises(AccessDenied):
            cohort_coverage(
                db,
                researcher,
                study.id,
                participant_ids=(outside.id,),
                start_date=local_day,
                end_date=local_day,
            )


def test_bulk_date_coverage_returns_explicit_daily_and_missing_cells(app) -> None:
    first = date(2024, 3, 1)
    second = date(2024, 3, 2)
    with app.state.session_factory() as db:
        study = create_study(db, "DATECOVERAGE")
        researcher = create_user(db, "researcher-date-coverage@example.test")
        patient = create_user(db, "patient-date-coverage@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-DATE-COVERAGE")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, first, value_integer=0, observed_count=1
        )
        db.commit()

    with app.state.session_factory() as db:
        coverage = cohort_date_coverage(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=first,
            end_date=second,
        )
        assert len(coverage) == 1
        steps = [row for row in coverage[0].rows if row.metric == MetricName.STEPS]
        availability = [
            (row.local_date, row.daily_available, row.raw_detail_available) for row in steps
        ]
        assert availability == [
            (first, True, False),
            (second, False, False),
        ]
        bounds = available_date_range(
            db,
            researcher,
            participant.id,
            study_id=study.id,
        )
        assert bounds.daily_first_date == first
        assert bounds.daily_last_date == first
        assert bounds.raw_first_date is None
        assert bounds.raw_last_date is None
        cohort_bounds = cohort_available_date_range(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
        )
        assert cohort_bounds.participant_count == 1
        assert cohort_bounds.daily_first_date == first


def test_descriptive_comparison_labels_daily_mean_weighting_without_clinical_claims(app) -> None:
    local_day = date(2024, 4, 1)
    next_day = local_day + timedelta(days=1)
    with app.state.session_factory() as db:
        study = create_study(db, "COMPARE")
        researcher = create_user(db, "researcher-compare@example.test")
        first_user = create_user(db, "patient-compare-one@example.test")
        second_user = create_user(db, "patient-compare-two@example.test")
        grant_researcher(db, researcher, study)
        first, _ = create_participant(db, first_user, study, code="P-COMPARE-1")
        second, _ = create_participant(db, second_user, study, code="P-COMPARE-2")
        for participant, bpm in ((first, Decimal("60.0")), (second, Decimal("80.0"))):
            publish_demo_daily_summary(
                db,
                participant.id,
                MetricName.HEART_RATE,
                local_day,
                value_decimal=bpm,
                observed_count=2,
            )
        publish_demo_daily_summary(
            db,
            first.id,
            MetricName.SLEEP,
            local_day,
            observed_count=None,
        )
        publish_demo_daily_summary(
            db,
            first.id,
            MetricName.SLEEP,
            next_day,
            value_decimal=Decimal("420.0"),
            observed_count=1,
        )
        db.commit()

    with app.state.session_factory() as db:
        rows = descriptive_comparison(
            db,
            researcher,
            study.id,
            participant_ids=(first.id, second.id),
            start_date=local_day,
            end_date=local_day,
            metrics=(MetricName.HEART_RATE,),
        )
        assert [row.value_decimal for row in rows] == [Decimal("60.0000"), Decimal("80.0000")]
        assert [row.value_days for row in rows] == [1, 1]
        assert all("daily means" in row.aggregation for row in rows)
        assert all("resting" in row.aggregation for row in rows)
        sleep_rows = descriptive_comparison(
            db,
            researcher,
            study.id,
            participant_ids=(first.id,),
            start_date=local_day,
            end_date=next_day,
            metrics=(MetricName.SLEEP,),
        )
        assert len(sleep_rows) == 1
        assert sleep_rows[0].available_days == 2
        assert sleep_rows[0].value_days == 1
        assert sleep_rows[0].value_decimal == Decimal("420.0000")
        # A partial unknown session count must not be presented as a total.
        assert sleep_rows[0].session_count is None


def test_comparison_retains_selected_revision_when_current_source_moves_dates(
    app, tmp_path, monkeypatch
) -> None:
    """A later pointer removal cannot erase lineage for values already selected."""

    storage = PrivateStorage(tmp_path)
    original_day = date(2026, 5, 4)
    moved_day = original_day + timedelta(days=1)
    with app.state.session_factory() as db:
        study = create_study(db, "COMPARISONMOVED")
        researcher = create_user(db, "comparison-moved-researcher@example.test")
        patient = create_user(db, "comparison-moved-patient@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-COMPARISON-MOVED")
        first_claim = _claim(db, participant.id, storage, "comparison-moved-first")
        publish_contribution(
            db,
            storage,
            first_claim,
            _contribution(steps=(_step(original_day, revision=1, count=10),)),
            provenance=ProvenanceKind.MOCK,
        )
        db.commit()

    original = research_module._comparison_lineage_metadata

    def move_source_after_values(*args, **kwargs):
        with app.state.session_factory() as writer:
            moved_claim = _claim(writer, participant.id, storage, "comparison-moved-later")
            publish_contribution(
                writer,
                storage,
                moved_claim,
                _contribution(steps=(_step(moved_day, revision=2, count=20),)),
                provenance=ProvenanceKind.UPLOAD,
            )
            writer.commit()
        return original(*args, **kwargs)

    monkeypatch.setattr(research_module, "_comparison_lineage_metadata", move_source_after_values)
    with app.state.session_factory() as db:
        rows = descriptive_comparison(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=original_day,
            end_date=original_day,
            metrics=(MetricName.STEPS,),
        )

    assert len(rows) == 1
    assert rows[0].value_integer == 10
    assert rows[0].provenance == ("mock",)
    assert rows[0].synthetic_status == "synthetic"


def test_comparison_retains_selected_revision_when_current_source_replaces_same_date(
    app, tmp_path, monkeypatch
) -> None:
    """Lineage remains tied to the old value when a current pointer is replaced."""

    storage = PrivateStorage(tmp_path)
    local_day = date(2026, 5, 6)
    with app.state.session_factory() as db:
        study = create_study(db, "COMPARISONREPLACED")
        researcher = create_user(db, "comparison-replaced-researcher@example.test")
        patient = create_user(db, "comparison-replaced-patient@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-COMPARISON-REPLACED")
        first_claim = _claim(db, participant.id, storage, "comparison-replaced-first")
        publish_contribution(
            db,
            storage,
            first_claim,
            _contribution(steps=(_step(local_day, revision=1, count=10),)),
            provenance=ProvenanceKind.MOCK,
        )
        db.commit()

    original = research_module._comparison_lineage_metadata

    def replace_source_after_values(*args, **kwargs):
        with app.state.session_factory() as writer:
            replacement_claim = _claim(writer, participant.id, storage, "comparison-replaced-later")
            publish_contribution(
                writer,
                storage,
                replacement_claim,
                _contribution(steps=(_step(local_day, revision=2, count=99),)),
                provenance=ProvenanceKind.UPLOAD,
            )
            writer.commit()
        return original(*args, **kwargs)

    monkeypatch.setattr(
        research_module,
        "_comparison_lineage_metadata",
        replace_source_after_values,
    )
    with app.state.session_factory() as db:
        rows = descriptive_comparison(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            metrics=(MetricName.STEPS,),
        )

    assert len(rows) == 1
    assert rows[0].value_integer == 10
    assert rows[0].provenance == ("mock",)
    assert rows[0].synthetic_status == "synthetic"


def test_sleep_detail_derives_complete_stages_and_keeps_pending_duration_unknown(
    app, tmp_path
) -> None:
    storage = PrivateStorage(tmp_path)
    complete_day = date(2026, 5, 8)
    pending_day = complete_day + timedelta(days=1)
    with app.state.session_factory() as db:
        study = create_study(db, "SLEEPDETAILDURATION")
        researcher = create_user(db, "sleep-detail-researcher@example.test")
        patient = create_user(db, "sleep-detail-patient@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-SLEEP-DETAIL")
        complete_claim = _claim(db, participant.id, storage, "sleep-detail-complete")
        publish_contribution(
            db,
            storage,
            complete_claim,
            _contribution(sleep=(_sleep(complete_day, key="complete", summary=None),)),
            provenance=ProvenanceKind.UPLOAD,
        )
        pending_claim = _claim(db, participant.id, storage, "sleep-detail-pending")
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
        db.commit()

    with app.state.session_factory() as db:
        daily = {
            row.local_date: row
            for row in daily_trends(
                db,
                researcher,
                participant.id,
                start_date=complete_day,
                end_date=pending_day,
                study_id=study.id,
            )
            if row.metric == MetricName.SLEEP
        }
        details = {
            row.end_local_date: row
            for row in sleep_sessions(
                db,
                researcher,
                participant.id,
                start_date=complete_day,
                end_date=pending_day,
                study_id=study.id,
            )
        }

    assert daily[complete_day].value_decimal == Decimal("480.0000")
    assert details[complete_day].asleep_minutes == daily[complete_day].value_decimal
    assert daily[pending_day].value_decimal is None
    assert details[pending_day].asleep_minutes is None


def test_sleep_query_uses_end_local_date_and_returns_offsets_without_source_keys(app) -> None:
    end_day = date(2025, 1, 2)
    start = datetime(2025, 1, 2, 7, tzinfo=UTC)
    end = start + timedelta(hours=8)
    with app.state.session_factory() as db:
        study = create_study(db, "SLEEPQUERY")
        researcher = create_user(db, "researcher-sleep-query@example.test")
        patient = create_user(db, "patient-sleep-query@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-SLEEPQUERY")
        revision = SleepSessionRevision(
            participant_id=participant.id,
            source_origin="private-origin",
            source_key="private-key",
            revision=1,
            source_revision=1,
            semantic_digest="a" * 64,
            start_time_utc=start,
            end_time_utc=end,
            start_offset_seconds=-28800,
            end_offset_seconds=-28800,
            end_local_date=end_day,
            sleep_type=SleepType.STAGES,
            processed=True,
            stages_status=SleepStagesStatus.AVAILABLE,
            summary={"asleep_minutes": 420},
            provenance=ProvenanceKind.MOCK,
            input_lineage=[{"provenance": "mock", "raw_contribution_id": None}],
        )
        db.add(revision)
        db.flush()
        db.add(
            SleepStageRevision(
                session_revision_id=revision.id,
                position=0,
                start_time_utc=start,
                end_time_utc=end,
                start_offset_seconds=-28800,
                end_offset_seconds=-28800,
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
            source_origin="private-origin-peer",
            source_key="private-key-peer",
            revision=1,
            source_revision=1,
            semantic_digest="z" * 64,
            start_time_utc=start,
            end_time_utc=end,
            start_offset_seconds=64_800,
            end_offset_seconds=64_800,
            end_local_date=end_day + timedelta(days=1),
            sleep_type=SleepType.STAGES,
            processed=False,
            stages_status=SleepStagesStatus.PENDING,
            summary=None,
            provenance=ProvenanceKind.MOCK,
            input_lineage=[{"provenance": "mock", "raw_contribution_id": None}],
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
        publish_demo_daily_summary(
            db,
            participant.id,
            MetricName.SLEEP,
            end_day,
            observed_count=None,
        )
        db.commit()

    with app.state.session_factory() as db:
        rows = sleep_sessions(
            db,
            researcher,
            participant.id,
            start_date=end_day,
            end_date=end_day,
            study_id=study.id,
        )
        assert len(rows) == 1
        assert rows[0].end_local_date == end_day
        assert rows[0].stages[0].start_offset_seconds == -28800
        assert not hasattr(rows[0], "source_key")
        assert available_raw_detail_dates(
            db,
            researcher,
            participant.id,
            metric=MetricName.SLEEP,
            start_date=end_day,
            end_date=end_day + timedelta(days=1),
            study_id=study.id,
        ) == [end_day]
        assert (
            available_raw_detail_dates(
                db,
                researcher,
                participant.id,
                metric=MetricName.SLEEP,
                start_date=end_day + timedelta(days=1),
                end_date=end_day + timedelta(days=1),
                study_id=study.id,
            )
            == []
        )
        date_coverage = cohort_date_coverage(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=end_day,
            end_date=end_day + timedelta(days=1),
        )
        sleep_dates = [row for row in date_coverage[0].rows if row.metric == MetricName.SLEEP]
        sleep_availability = [
            (
                row.local_date,
                row.daily_available,
                row.raw_detail_available,
                row.raw_detail_session_count,
            )
            for row in sleep_dates
        ]
        assert sleep_availability == [
            (end_day, True, True, 1),
            (end_day + timedelta(days=1), False, False, None),
        ]
        coverage = metric_coverage(
            db,
            researcher,
            participant.id,
            start_date=end_day,
            end_date=end_day + timedelta(days=1),
            study_id=study.id,
        )
        sleep_coverage = next(item for item in coverage if item.metric == MetricName.SLEEP)
        assert sleep_coverage.raw_detail_days == 1
        assert sleep_coverage.raw_detail_session_count == 1
        bounds = available_date_range(db, researcher, participant.id, study_id=study.id)
        assert bounds.raw_first_date == end_day
        assert bounds.raw_last_date == end_day
        db.commit()
