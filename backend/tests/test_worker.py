from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select

from app.jobs import ClaimLostError, claim_next_job, complete_claim, create_import_job, fail_claim
from app.models import (
    ContributionKind,
    JobStatus,
    RawContribution,
)

from .conftest import create_participant, create_study, create_user


def _raw_contribution(session, participant_id, *, digest: str) -> RawContribution:
    contribution = RawContribution(
        participant_id=participant_id,
        kind=ContributionKind.UPLOAD,
        content_digest=digest,
        relative_path=f"raw/{digest}.zip",
        source_label="fixture",
        parser_version="fitbit-research-export/v1",
        is_synthetic=True,
    )
    session.add(contribution)
    session.flush()
    return contribution


def test_expired_lease_is_reclaimed_and_stale_claimant_cannot_complete(app) -> None:
    with app.state.session_factory() as session:
        study = create_study(session, "LEASE")
        patient = create_user(session, "lease-patient@example.test")
        participant, _ = create_participant(session, patient, study, code="P-LEASE")
        raw = _raw_contribution(session, participant.id, digest="a" * 64)
        job = create_import_job(session, participant.id, raw, requested_by_user_id=patient.id)
        job_id = job.id
        session.commit()

    now = datetime.now(UTC)
    with app.state.session_factory() as session:
        first = claim_next_job(session, now=now, lease_seconds=30)
        assert first is not None
        assert first.job_id == job_id
        session.commit()

    with app.state.session_factory() as session:
        reclaimed = claim_next_job(session, now=now + timedelta(seconds=31), lease_seconds=30)
        assert reclaimed is not None
        assert reclaimed.job_id == job_id
        assert reclaimed.claim_token != first.claim_token
        job = session.get(type(first.job), job_id)
        assert job is not None
        assert job.attempt_count == 2
        session.commit()

    with app.state.session_factory() as session:
        with pytest.raises(ClaimLostError):
            complete_claim(session, first, now=now + timedelta(seconds=32))
        complete_claim(session, reclaimed, now=now + timedelta(seconds=32))
        session.commit()

    with app.state.session_factory() as session:
        job = session.scalar(select(type(first.job)).where(type(first.job).id == job_id))
        assert job is not None
        assert job.status == JobStatus.SUCCEEDED


def test_expired_final_lease_is_finalized_without_reselecting_the_same_job(app) -> None:
    """An expired final attempt must leave the claim query after one finalization."""

    with app.state.session_factory() as session:
        study = create_study(session, "FINAL-LEASE")
        patient = create_user(session, "final-lease@example.test")
        participant, _ = create_participant(session, patient, study, code="P-FINAL-LEASE")
        raw = _raw_contribution(session, participant.id, digest="d" * 64)
        create_import_job(
            session,
            participant.id,
            raw,
            requested_by_user_id=patient.id,
            max_attempts=1,
        )
        now = datetime.now(UTC)
        claim = claim_next_job(session, now=now, lease_seconds=1)
        assert claim is not None
        session.commit()

    selections = 0

    def stop_after_repeated_selection(*args) -> None:
        nonlocal selections
        statement = args[2]
        if statement.startswith("SELECT ingestion_jobs."):
            selections += 1
            if selections > 5:
                raise AssertionError("expired final lease was selected repeatedly")

    event.listen(app.state.engine, "before_cursor_execute", stop_after_repeated_selection)
    try:
        with app.state.session_factory() as session:
            assert claim_next_job(session, now=now + timedelta(seconds=2)) is None
            session.commit()
    finally:
        event.remove(app.state.engine, "before_cursor_execute", stop_after_repeated_selection)


def test_transient_failure_retries_with_a_bounded_backoff_then_becomes_final(app) -> None:
    with app.state.session_factory() as session:
        study = create_study(session, "RETRY")
        patient = create_user(session, "retry-patient@example.test")
        participant, _ = create_participant(session, patient, study, code="P-RETRY")
        raw = _raw_contribution(session, participant.id, digest="b" * 64)
        job = create_import_job(
            session,
            participant.id,
            raw,
            requested_by_user_id=patient.id,
            max_attempts=2,
        )
        job_id = job.id
        session.commit()

    now = datetime.now(UTC)
    with app.state.session_factory() as session:
        first = claim_next_job(session, now=now)
        assert first is not None
        fail_claim(session, first, code="provider_timeout", transient=True, now=now)
        session.commit()

    with app.state.session_factory() as session:
        waiting = session.get(type(first.job), job_id)
        assert waiting is not None
        assert waiting.status == JobStatus.QUEUED
        assert waiting.next_run_at > now
        later = claim_next_job(session, now=waiting.next_run_at)
        assert later is not None
        fail_claim(
            session,
            later,
            code="provider_timeout",
            transient=True,
            now=waiting.next_run_at,
        )
        session.commit()

    with app.state.session_factory() as session:
        final = session.get(type(first.job), job_id)
        assert final is not None
        assert final.status == JobStatus.FAILED
        assert final.failure_code == "provider_timeout"


def test_due_ingestion_retry_keeps_its_original_created_order(app) -> None:
    queued_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        study = create_study(session, "RETRY-ORDER")
        patient = create_user(session, "retry-order-patient@example.test")
        participant, _ = create_participant(session, patient, study, code="P-RETRY-ORDER")
        older_raw = _raw_contribution(session, participant.id, digest="e" * 64)
        older = create_import_job(
            session,
            participant.id,
            older_raw,
            requested_by_user_id=patient.id,
        )
        older.created_at = queued_at - timedelta(seconds=100)
        older.next_run_at = queued_at
        newer_raw = _raw_contribution(session, participant.id, digest="f" * 64)
        newer = create_import_job(
            session,
            participant.id,
            newer_raw,
            requested_by_user_id=patient.id,
        )
        newer.created_at = queued_at - timedelta(seconds=10)
        newer.next_run_at = queued_at + timedelta(seconds=4)
        first = claim_next_job(session, now=queued_at)
        assert first is not None and first.job_id == older.id
        retried = fail_claim(
            session,
            first,
            code="provider_timeout",
            transient=True,
            now=queued_at,
        )
        assert retried.next_run_at == queued_at + timedelta(seconds=5)
        older_id = older.id
        session.commit()

    with app.state.session_factory() as session:
        retry = claim_next_job(session, now=queued_at + timedelta(seconds=6))
        assert retry is not None and retry.job_id == older_id
        session.commit()


def test_long_lived_session_refreshes_claim_before_allowing_completion(app) -> None:
    with app.state.session_factory() as session:
        study = create_study(session, "STALE-CLAIM")
        patient = create_user(session, "stale-claim@example.test")
        participant, _ = create_participant(session, patient, study, code="P-STALE-CLAIM")
        raw = _raw_contribution(session, participant.id, digest="c" * 64)
        job = create_import_job(session, participant.id, raw, requested_by_user_id=patient.id)
        job_id = job.id
        session.commit()

    now = datetime.now(UTC)
    with app.state.session_factory() as long_lived:
        first = claim_next_job(long_lived, now=now, lease_seconds=10)
        assert first is not None
        long_lived.commit()

        with app.state.session_factory() as replacement_session:
            replacement = claim_next_job(
                replacement_session, now=now + timedelta(seconds=11), lease_seconds=10
            )
            assert replacement is not None and replacement.job_id == job_id
            replacement_session.commit()

        with pytest.raises(ClaimLostError):
            complete_claim(long_lived, first, now=now + timedelta(seconds=12))
        long_lived.rollback()
