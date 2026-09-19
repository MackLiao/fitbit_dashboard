"""Explicit, local-only bootstrap commands; importing the API never runs these."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.config import DEMO_CONSENT_DOCUMENT_VERSION, Settings, get_settings
from app.db import create_database_engine, create_session_factory
from app.ingestion import build_sample_archive
from app.models import (
    ConsentRecord,
    ConsentStatus,
    Enrollment,
    EnrollmentStatus,
    Membership,
    MembershipRole,
    Participant,
    Study,
    User,
)
from app.security import hash_password, normalize_email, record_audit
from app.worker import run_worker_drain, run_worker_loop, run_worker_once

DEMO_PASSWORD = "fieldwork-demo-only"
DEMO_USERS = {
    "admin": "admin@example.test",
    "researcher": "researcher@example.test",
    "patient": "patient@example.test",
}


def _ensure_user(db: OrmSession, *, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None:
        user = User(
            email=normalize_email(email), password_hash=hash_password(password), is_active=True
        )
        db.add(user)
        db.flush()
    return user


def _ensure_membership(
    db: OrmSession, *, user: User, role: MembershipRole, study: Study | None
) -> Membership:
    membership = db.scalar(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.role == role,
            Membership.study_id == (study.id if study else None),
        )
    )
    if membership is None:
        membership = Membership(user_id=user.id, role=role, study_id=study.id if study else None)
        db.add(membership)
        db.flush()
    return membership


def bootstrap_admin(settings: Settings, *, email: str, password: str) -> None:
    """Create the initial global admin only when an operator explicitly invokes this command."""

    engine = create_database_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as db:
            user = _ensure_user(db, email=email, password=password)
            _ensure_membership(db, user=user, role=MembershipRole.ADMIN, study=None)
            record_audit(
                db,
                event_type="bootstrap.admin",
                target_type="user",
                target_id=user.id,
                actor_user_id=user.id,
            )
            db.commit()
    finally:
        engine.dispose()


def bootstrap_demo(settings: Settings, *, password: str = DEMO_PASSWORD) -> None:
    """Create a small synthetic-only demo safely and idempotently in explicit demo mode."""

    if settings.app_env == "production" or not settings.demo_mode:
        raise ValueError(
            "DEMO_MODE=true in a non-production environment is required for demo bootstrap."
        )

    engine = create_database_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as db:
            study = db.scalar(select(Study).where(Study.code == "DEMO"))
            if study is None:
                study = Study(code="DEMO", name="Fieldwork Demonstration Study", is_active=True)
                db.add(study)
                db.flush()

            admin = _ensure_user(db, email=DEMO_USERS["admin"], password=password)
            researcher = _ensure_user(db, email=DEMO_USERS["researcher"], password=password)
            patient = _ensure_user(db, email=DEMO_USERS["patient"], password=password)
            _ensure_membership(db, user=admin, role=MembershipRole.ADMIN, study=None)
            _ensure_membership(db, user=researcher, role=MembershipRole.RESEARCHER, study=study)

            participant = db.scalar(select(Participant).where(Participant.user_id == patient.id))
            if participant is None:
                participant = Participant(user_id=patient.id, participant_code="P-DEMO-001")
                db.add(participant)
                db.flush()
            enrollment = db.scalar(
                select(Enrollment).where(
                    Enrollment.participant_id == participant.id,
                    Enrollment.study_id == study.id,
                )
            )
            if enrollment is None:
                enrollment = Enrollment(
                    participant_id=participant.id,
                    study_id=study.id,
                    status=EnrollmentStatus.ACTIVE,
                    is_eligible=True,
                    sharing_enabled=True,
                )
                db.add(enrollment)
                db.flush()
            latest_consent = db.scalar(
                select(ConsentRecord)
                .where(ConsentRecord.enrollment_id == enrollment.id)
                .order_by(ConsentRecord.revision.desc())
                .limit(1)
            )
            if latest_consent is None:
                db.add(
                    ConsentRecord(
                        enrollment_id=enrollment.id,
                        revision=1,
                        document_version=DEMO_CONSENT_DOCUMENT_VERSION,
                        status=ConsentStatus.GRANTED,
                        recorded_by_user_id=patient.id,
                    )
                )
            record_audit(
                db,
                event_type="demo.bootstrap",
                target_type="study",
                target_id=study.id,
                actor_user_id=admin.id,
                study_id=study.id,
                details={"synthetic": True},
            )
            db.commit()
    finally:
        engine.dispose()


def generate_sample_archive(settings: Settings, *, output: Path, seed: str = "sample") -> None:
    """Write the documented synthetic fixture only when an operator enabled demo mode."""

    if settings.app_env == "production" or not settings.demo_mode:
        raise ValueError(
            "DEMO_MODE=true in a non-production environment is required for sample generation."
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(build_sample_archive(seed=seed))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fieldwork local administration commands")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("bootstrap-admin", help="Create or ensure a global administrator")
    admin.add_argument("--email", required=True)
    admin.add_argument("--password", required=True)
    demo = commands.add_parser(
        "demo-bootstrap", help="Create synthetic demonstration accounts and one study"
    )
    demo.add_argument("--password", default=DEMO_PASSWORD)
    worker = commands.add_parser("worker", help="Run the separate durable ingestion worker")
    worker_commands = worker.add_subparsers(dest="worker_command", required=True)
    worker_once = worker_commands.add_parser("once", help="Claim and process at most one due job")
    worker_once.add_argument(
        "--no-schedule-sources",
        action="store_false",
        dest="schedule_sources",
        help="Do not queue due mock sources before claiming a job.",
    )
    worker_drain = worker_commands.add_parser(
        "drain", help="Process due jobs until the queue is empty"
    )
    worker_drain.add_argument("--max-jobs", type=int, default=None)
    worker_loop = worker_commands.add_parser("loop", help="Poll for due jobs until interrupted")
    worker_loop.add_argument("--poll-seconds", type=float, default=5.0)
    sample = commands.add_parser(
        "generate-sample-archive",
        help="Write the documented synthetic ZIP fixture in explicit demo mode",
    )
    sample.add_argument("--output", type=Path, required=True)
    sample.add_argument("--seed", default="sample")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = get_settings()
    if args.command == "bootstrap-admin":
        bootstrap_admin(settings, email=args.email, password=args.password)
        print("Administrator bootstrap completed.")
    elif args.command == "demo-bootstrap":
        bootstrap_demo(settings, password=args.password)
        print("Synthetic demo bootstrap completed. No production data or credentials were created.")
    elif args.command == "generate-sample-archive":
        generate_sample_archive(settings, output=args.output, seed=args.seed)
        print(f"Synthetic sample archive written to {args.output}.")
    elif args.command == "worker":
        if args.worker_command == "once":
            result = run_worker_once(settings, schedule_sources=args.schedule_sources)
            if result is None:
                print("No due worker job.")
            else:
                status_value = (
                    result.status.value if result.status is not None else result.failure_code
                )
                print(f"Worker processed one job: {status_value}.")
        elif args.worker_command == "drain":
            if args.max_jobs is not None and args.max_jobs < 1:
                raise ValueError("--max-jobs must be positive when supplied")
            processed = run_worker_drain(settings, max_jobs=args.max_jobs)
            print(f"Worker processed {processed} job(s).")
        elif args.worker_command == "loop":
            if args.poll_seconds <= 0:
                raise ValueError("--poll-seconds must be positive")
            run_worker_loop(settings, poll_seconds=args.poll_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
