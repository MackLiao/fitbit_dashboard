"""Deterministic, nonproduction Fieldwork demo seed data.

The seed is deliberately explicit: it creates a fixed three-calendar-year
synthetic history in bulk and then publishes a few recent raw windows through
the ordinary immutable contribution path.  Durable marker rows make a rerun
preserve current imports, deliberate removals, and participation decisions.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import insert, select
from sqlalchemy.orm import Session as OrmSession

from app.config import DEMO_CONSENT_DOCUMENT_VERSION, Settings
from app.db import create_database_engine, create_session_factory
from app.ingestion import ARCHIVE_FORMAT, parse_synthetic_archive
from app.jobs import claim_job_by_id, create_import_job
from app.models import (
    ConsentRecord,
    ConsentStatus,
    ContributionKind,
    CurrentDailySummary,
    CurrentDatasetPartition,
    CurrentSleepSession,
    DailySummaryRevision,
    DemoSeedMarker,
    Enrollment,
    EnrollmentStatus,
    Membership,
    MembershipRole,
    MetricName,
    Participant,
    ProvenanceKind,
    RawContribution,
    SleepSessionRevision,
    Study,
    User,
)
from app.publication import (
    PublicationAuthorizationError,
    assert_collection_authorized,
    publish_contribution,
)
from app.security import hash_password, normalize_email, record_audit
from app.storage import PrivateStorage

DEMO_PASSWORD = "fieldwork-demo-only"
DEMO_USERS = {
    "admin": "admin@example.test",
    "researcher": "researcher@example.test",
    "patient": "patient@example.test",
}
DEMO_SEED_VERSION = "fieldwork-demo-v1"
DEMO_HISTORY_START = date(2023, 3, 9)
DEMO_ANCHOR_END = date(2026, 3, 8)
DEMO_CALENDAR_DAYS = (DEMO_ANCHOR_END - DEMO_HISTORY_START).days + 1
DEMO_PRIMARY_PARTICIPANT_COUNT = 100
DEMO_RAW_PARTICIPANT_COUNT = 5
DEMO_RAW_WINDOW_DAYS = 7
DEMO_RAW_WINDOW_START_HOUR = 7
DEMO_RAW_WINDOW_HOURS = 12
DEMO_RAW_STEP_INTERVAL_MINUTES = 15
DEMO_RAW_HEART_RATE_SAMPLE_MINUTES = 5
DEMO_UUID_NAMESPACE = uuid.UUID("ce5526dd-a744-4fd2-a269-1f81a1bb9f85")
DEMO_INSERT_BATCH_SIZE = 5_000


@dataclass(frozen=True)
class DemoSeedReport:
    seed_version: str
    anchor_start_date: date
    anchor_end_date: date
    calendar_days: int
    primary_participants: int
    secondary_fixture_participants: int
    daily_summary_rows_seeded: int
    daily_participants_preserved: int
    raw_windows_seeded: int
    raw_windows_preserved: int
    raw_observation_rows: int


@dataclass(frozen=True)
class _DemoParticipant:
    index: int
    participant_id: uuid.UUID
    user_id: uuid.UUID


def seed_demo(
    settings: Settings,
    *,
    password: str = DEMO_PASSWORD,
    participant_count: int = DEMO_PRIMARY_PARTICIPANT_COUNT,
    raw_participant_count: int = DEMO_RAW_PARTICIPANT_COUNT,
    raw_window_days: int = DEMO_RAW_WINDOW_DAYS,
) -> DemoSeedReport:
    """Create the fixed nonproduction demo without changing existing decisions.

    ``participant_count`` is internal test support; the public CLI always uses
    the full 100-participant default.  It is bounded so a local seed cannot
    silently become an unbounded workload.
    """

    _validate_seed_request(
        settings,
        participant_count=participant_count,
        raw_participant_count=raw_participant_count,
        raw_window_days=raw_window_days,
    )
    engine = create_database_engine(settings)
    session_factory = create_session_factory(engine)
    storage = PrivateStorage(settings.private_storage_root)
    try:
        with session_factory() as db:
            primary, participants = _ensure_primary_demo(db, password, participant_count)
            secondary_count = _ensure_secondary_fixture(db, password)
            admin = _ensure_user(db, DEMO_USERS["admin"], password)
            record_audit(
                db,
                event_type="demo.seed",
                target_type="study",
                target_id=primary.id,
                actor_user_id=admin.id,
                study_id=primary.id,
                details={
                    "seed_version": DEMO_SEED_VERSION,
                    "anchor_end_date": DEMO_ANCHOR_END.isoformat(),
                    "primary_participants": participant_count,
                    "synthetic": True,
                },
            )
            db.commit()

        with session_factory() as db:
            daily_rows, preserved_daily = _seed_daily_history(db, participants)
            db.commit()

        raw_seeded, raw_preserved, raw_rows = _seed_raw_windows(
            session_factory,
            storage,
            participants[:raw_participant_count],
            raw_window_days,
        )
        return DemoSeedReport(
            seed_version=DEMO_SEED_VERSION,
            anchor_start_date=DEMO_HISTORY_START,
            anchor_end_date=DEMO_ANCHOR_END,
            calendar_days=DEMO_CALENDAR_DAYS,
            primary_participants=participant_count,
            secondary_fixture_participants=secondary_count,
            daily_summary_rows_seeded=daily_rows,
            daily_participants_preserved=preserved_daily,
            raw_windows_seeded=raw_seeded,
            raw_windows_preserved=raw_preserved,
            raw_observation_rows=raw_rows,
        )
    finally:
        engine.dispose()


def _validate_seed_request(
    settings: Settings,
    *,
    participant_count: int,
    raw_participant_count: int,
    raw_window_days: int,
) -> None:
    if settings.app_env == "production" or not settings.demo_mode:
        raise ValueError(
            "DEMO_MODE=true in a non-production environment is required for demo seeding."
        )
    if not 1 <= participant_count <= DEMO_PRIMARY_PARTICIPANT_COUNT:
        raise ValueError("participant_count must be between 1 and 100")
    if not 0 <= raw_participant_count <= participant_count:
        raise ValueError("raw_participant_count must not exceed participant_count")
    if not 1 <= raw_window_days <= 31:
        raise ValueError("raw_window_days must be between 1 and 31")


def _ensure_primary_demo(
    db: OrmSession, password: str, participant_count: int
) -> tuple[Study, list[_DemoParticipant]]:
    study = db.scalar(select(Study).where(Study.code == "DEMO"))
    if study is None:
        study = Study(code="DEMO", name="Fieldwork Demonstration Study", is_active=True)
        db.add(study)
        db.flush()

    admin = _ensure_user(db, DEMO_USERS["admin"], password)
    researcher = _ensure_user(db, DEMO_USERS["researcher"], password)
    _ensure_membership(db, admin, MembershipRole.ADMIN, None)
    _ensure_membership(db, researcher, MembershipRole.RESEARCHER, study)

    participants: list[_DemoParticipant] = []
    for index in range(1, participant_count + 1):
        email = DEMO_USERS["patient"] if index == 1 else f"demo-patient-{index:03d}@example.test"
        user = _ensure_user(db, email, password)
        participant = db.scalar(select(Participant).where(Participant.user_id == user.id))
        if participant is None:
            participant = Participant(user_id=user.id, participant_code=f"P-DEMO-{index:03d}")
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
        _ensure_initial_demo_consent(db, enrollment, user.id)
        participants.append(_DemoParticipant(index, participant.id, user.id))
    return study, participants


def _ensure_secondary_fixture(db: OrmSession, password: str) -> int:
    """Create one explicitly separate secondary-study denial fixture."""

    study = db.scalar(select(Study).where(Study.code == "DEMO-SECONDARY"))
    if study is None:
        study = Study(
            code="DEMO-SECONDARY",
            name="Fieldwork Secondary Authorization Fixture",
            is_active=True,
        )
        db.add(study)
        db.flush()
    researcher = _ensure_user(db, "researcher-secondary@example.test", password)
    patient = _ensure_user(db, "patient-secondary@example.test", password)
    _ensure_membership(db, researcher, MembershipRole.RESEARCHER, study)
    participant = db.scalar(select(Participant).where(Participant.user_id == patient.id))
    if participant is None:
        participant = Participant(user_id=patient.id, participant_code="P-DEMO-SECOND-001")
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
    _ensure_initial_demo_consent(db, enrollment, patient.id)
    return 1


def _ensure_user(db: OrmSession, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None:
        user = User(
            email=normalize_email(email),
            password_hash=hash_password(password),
            is_active=True,
        )
        db.add(user)
        db.flush()
    return user


def _ensure_membership(
    db: OrmSession,
    user: User,
    role: MembershipRole,
    study: Study | None,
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


def _ensure_initial_demo_consent(
    db: OrmSession, enrollment: Enrollment, user_id: uuid.UUID
) -> None:
    latest = db.scalar(
        select(ConsentRecord)
        .where(ConsentRecord.enrollment_id == enrollment.id)
        .order_by(ConsentRecord.revision.desc())
        .limit(1)
    )
    if latest is None:
        db.add(
            ConsentRecord(
                enrollment_id=enrollment.id,
                revision=1,
                document_version=DEMO_CONSENT_DOCUMENT_VERSION,
                status=ConsentStatus.GRANTED,
                recorded_by_user_id=user_id,
            )
        )


def _seed_daily_history(
    db: OrmSession, participants: Sequence[_DemoParticipant]
) -> tuple[int, int]:
    participant_ids = tuple(item.participant_id for item in participants)
    markers = {
        marker.participant_id: marker
        for marker in db.scalars(
            select(DemoSeedMarker).where(
                DemoSeedMarker.participant_id.in_(participant_ids),
                DemoSeedMarker.seed_version == DEMO_SEED_VERSION,
            )
        )
    }
    existing = _participants_with_current_data(db, participant_ids)
    to_seed = [item for item in participants if item.participant_id not in markers]
    summaries: list[dict] = []
    pointers: list[dict] = []
    inserted = 0
    preserved = 0

    for item in to_seed:
        if item.participant_id in existing:
            db.add(
                DemoSeedMarker(
                    participant_id=item.participant_id,
                    seed_version=DEMO_SEED_VERSION,
                    anchor_end_date=DEMO_ANCHOR_END,
                    daily_seed_state="preserved_existing_data",
                    raw_seed_state="preserved_existing_data",
                )
            )
            preserved += 1
            continue
        for day_index in range(DEMO_CALENDAR_DAYS):
            local_day = DEMO_HISTORY_START + timedelta(days=day_index)
            if _is_intentionally_missing(item.index, day_index):
                continue
            for metric, value_integer, value_decimal, observed_count in _daily_rows(
                item.index, day_index
            ):
                summary_id = _deterministic_id(
                    "daily-summary",
                    item.index,
                    metric.value,
                    local_day.isoformat(),
                )
                summaries.append(
                    {
                        "id": summary_id,
                        "participant_id": item.participant_id,
                        "metric": metric,
                        "local_date": local_day,
                        "revision": 1,
                        "value_integer": value_integer,
                        "value_decimal": value_decimal,
                        "observed_count": observed_count,
                        "raw_observation_count": None,
                        "conflict_count": 0,
                        "provenance": ProvenanceKind.DEMO_SUMMARY,
                        "input_lineage": [
                            {
                                "provenance": ProvenanceKind.DEMO_SUMMARY.value,
                                "raw_contribution_id": None,
                            }
                        ],
                        "partition_id": None,
                    }
                )
                pointers.append(
                    {
                        "id": _deterministic_id(
                            "daily-current",
                            item.index,
                            metric.value,
                            local_day.isoformat(),
                        ),
                        "participant_id": item.participant_id,
                        "metric": metric,
                        "local_date": local_day,
                        "summary_revision_id": summary_id,
                    }
                )
                inserted += 1
                if len(summaries) >= DEMO_INSERT_BATCH_SIZE:
                    db.execute(insert(DailySummaryRevision), summaries)
                    db.execute(insert(CurrentDailySummary), pointers)
                    summaries.clear()
                    pointers.clear()
        db.add(
            DemoSeedMarker(
                participant_id=item.participant_id,
                seed_version=DEMO_SEED_VERSION,
                anchor_end_date=DEMO_ANCHOR_END,
                daily_seed_state="seeded",
                raw_seed_state="pending",
            )
        )
    if summaries:
        db.execute(insert(DailySummaryRevision), summaries)
        db.execute(insert(CurrentDailySummary), pointers)
    return inserted, preserved


def _participants_with_current_data(
    db: OrmSession, participant_ids: tuple[uuid.UUID, ...]
) -> set[uuid.UUID]:
    result: set[uuid.UUID] = set()
    for model in (CurrentDailySummary, CurrentDatasetPartition, CurrentSleepSession):
        result.update(
            db.scalars(
                select(model.participant_id).where(model.participant_id.in_(participant_ids))
            )
        )
    return result


def _daily_rows(
    participant_index: int, day_index: int
) -> tuple[tuple[MetricName, int | None, Decimal | None, int], ...]:
    steps = 2_000 + ((participant_index * 977 + day_index * 193) % 11_000)
    if (participant_index * 37 + day_index) % 173 == 0:
        steps = 0
    heart_rate = Decimal(54 + ((participant_index * 11 + day_index * 3) % 45)) + Decimal(
        (participant_index + day_index) % 10
    ) / Decimal(10)
    asleep_minutes = Decimal(330 + ((participant_index * 17 + day_index * 7) % 160)) + Decimal(
        (participant_index * 3 + day_index) % 10
    ) / Decimal(10)
    return (
        (MetricName.STEPS, steps, None, 1),
        (MetricName.HEART_RATE, None, heart_rate, 24 + ((participant_index + day_index) % 72)),
        (MetricName.SLEEP, None, asleep_minutes, 1),
    )


def _is_intentionally_missing(participant_index: int, day_index: int) -> bool:
    return (participant_index * 29 + day_index) % 211 == 0


def _seed_raw_windows(
    session_factory,
    storage: PrivateStorage,
    participants: Sequence[_DemoParticipant],
    raw_window_days: int,
) -> tuple[int, int, int]:
    seeded = 0
    preserved = 0
    raw_rows = 0
    start_date = DEMO_ANCHOR_END - timedelta(days=raw_window_days - 1)
    for item in participants:
        with session_factory() as db:
            marker = db.scalar(
                select(DemoSeedMarker)
                .where(
                    DemoSeedMarker.participant_id == item.participant_id,
                    DemoSeedMarker.seed_version == DEMO_SEED_VERSION,
                )
                .with_for_update()
            )
            if marker is None or marker.raw_seed_state != "pending":
                db.commit()
                continue
            if marker.daily_seed_state != "seeded" or _has_current_raw_window(
                db, item.participant_id, start_date
            ):
                marker.raw_seed_state = "preserved_existing_data"
                preserved += 1
                db.commit()
                continue
            try:
                assert_collection_authorized(db, item.participant_id)
            except PublicationAuthorizationError:
                marker.raw_seed_state = "skipped_ineligible"
                preserved += 1
                db.commit()
                continue
            archive = _build_raw_window_archive(item.index, start_date, raw_window_days)
            stored = storage.write_raw(archive, suffix=".zip")
            raw = RawContribution(
                participant_id=item.participant_id,
                kind=ContributionKind.UPLOAD,
                content_digest=stored.content_digest,
                relative_path=stored.relative_path,
                source_label="fieldwork-demo-raw",
                parser_version=ARCHIVE_FORMAT,
                is_synthetic=True,
            )
            db.add(raw)
            db.flush()
            job = create_import_job(
                db,
                item.participant_id,
                raw,
                requested_by_user_id=item.user_id,
            )
            raw_id = raw.id
            job_id = job.id
            db.commit()

        contribution = parse_synthetic_archive(archive)
        with session_factory() as db:
            claim = claim_job_by_id(db, job_id)
            if claim is None:
                raise RuntimeError("the demo raw-import job could not be claimed")
            db.commit()
        with session_factory() as db:
            raw = db.get(RawContribution, raw_id)
            if raw is None:
                raise RuntimeError("the demo raw contribution disappeared")
            raw.record_count = (
                len(contribution.steps)
                + len(contribution.heart_rate)
                + len(contribution.sleep_sessions)
            )
            publish_contribution(
                db,
                storage,
                claim,
                contribution,
                provenance=ProvenanceKind.MOCK,
            )
            db.commit()
        with session_factory() as db:
            marker = db.scalar(
                select(DemoSeedMarker)
                .where(
                    DemoSeedMarker.participant_id == item.participant_id,
                    DemoSeedMarker.seed_version == DEMO_SEED_VERSION,
                )
                .with_for_update()
            )
            if marker is None:
                raise RuntimeError("the demo seed marker disappeared")
            marker.raw_seed_state = "seeded"
            db.commit()
        seeded += 1
        raw_rows += (
            len(contribution.steps)
            + len(contribution.heart_rate)
            + len(contribution.sleep_sessions)
        )
    return seeded, preserved, raw_rows


def _has_current_raw_window(db: OrmSession, participant_id: uuid.UUID, start_date: date) -> bool:
    if (
        db.scalar(
            select(CurrentDatasetPartition.id).where(
                CurrentDatasetPartition.participant_id == participant_id,
                CurrentDatasetPartition.local_date.between(start_date, DEMO_ANCHOR_END),
            )
        )
        is not None
    ):
        return True
    return (
        db.scalar(
            select(CurrentSleepSession.id)
            .join(
                SleepSessionRevision,
                SleepSessionRevision.id == CurrentSleepSession.session_revision_id,
            )
            .where(
                CurrentSleepSession.participant_id == participant_id,
                SleepSessionRevision.end_local_date.between(start_date, DEMO_ANCHOR_END),
            )
        )
        is not None
    )


def _build_raw_window_archive(participant_index: int, start_date: date, days: int) -> bytes:
    """Build a fixed-metadata archive that the ordinary strict parser accepts."""

    offset = -25_200
    records: dict[str, list[dict]] = {
        "steps.ndjson": [],
        "heart-rate.ndjson": [],
        "sleep.ndjson": [],
    }
    step_intervals_per_day = DEMO_RAW_WINDOW_HOURS * 60 // DEMO_RAW_STEP_INTERVAL_MINUTES
    heart_rate_samples_per_day = DEMO_RAW_WINDOW_HOURS * 60 // DEMO_RAW_HEART_RATE_SAMPLE_MINUTES
    for day_offset in range(days):
        local_day = start_date + timedelta(days=day_offset)
        window_start = _local_instant(local_day, DEMO_RAW_WINDOW_START_HOUR, offset)
        for interval_index in range(step_intervals_per_day):
            if (participant_index + day_offset * 3 + interval_index) % 19 == 0:
                continue
            start = window_start + timedelta(
                minutes=DEMO_RAW_STEP_INTERVAL_MINUTES * interval_index
            )
            end = start + timedelta(minutes=DEMO_RAW_STEP_INTERVAL_MINUTES)
            count = (
                0
                if (participant_index * 5 + day_offset + interval_index) % 37 == 0
                else 20 + ((participant_index * 31 + day_offset * 17 + interval_index * 13) % 140)
            )
            records["steps.ndjson"].append(
                {
                    "start_time": start.isoformat(),
                    "end_time": end.isoformat(),
                    "start_utc_offset_seconds": offset,
                    "end_utc_offset_seconds": offset,
                    "count": count,
                    "source_key": (
                        f"demo-step-{participant_index}-{local_day.isoformat()}-{interval_index}"
                    ),
                    "source_revision": 1,
                }
            )
        for sample_index in range(heart_rate_samples_per_day):
            if (participant_index * 2 + day_offset * 5 + sample_index) % 41 == 0:
                continue
            sample = window_start + timedelta(
                minutes=DEMO_RAW_HEART_RATE_SAMPLE_MINUTES * sample_index
            )
            records["heart-rate.ndjson"].append(
                {
                    "sample_time": sample.isoformat(),
                    "utc_offset_seconds": offset,
                    "beats_per_minute": (
                        58 + ((participant_index * 7 + day_offset * 5 + sample_index) % 40)
                    ),
                    "source_key": (
                        f"demo-hr-{participant_index}-{local_day.isoformat()}-{sample_index}"
                    ),
                    "source_revision": 1,
                }
            )
        sleep_start = _local_instant(local_day - timedelta(days=1), 23, offset)
        sleep_end = _local_instant(local_day, 7, offset)
        stages = []
        stage_names = ("light", "deep", "rem", "awake")
        for stage_index, stage_type in enumerate(stage_names):
            stage_start = sleep_start + timedelta(hours=stage_index * 2)
            stage_end = stage_start + timedelta(hours=2)
            stages.append(
                {
                    "start_time": stage_start.isoformat(),
                    "end_time": stage_end.isoformat(),
                    "start_utc_offset_seconds": offset,
                    "end_utc_offset_seconds": offset,
                    "stage_type": stage_type,
                }
            )
        records["sleep.ndjson"].append(
            {
                "start_time": sleep_start.isoformat(),
                "end_time": sleep_end.isoformat(),
                "start_utc_offset_seconds": offset,
                "end_utc_offset_seconds": offset,
                "sleep_type": "stages",
                "processed": True,
                "stages_status": "available",
                "source_key": f"demo-sleep-{participant_index}-{local_day.isoformat()}",
                "source_revision": 1,
                "stages": stages,
            }
        )
    manifest = {
        "format": ARCHIVE_FORMAT,
        "synthetic": True,
        "source": "fieldwork-demo-raw",
        "files": {
            "steps": "steps.ndjson",
            "heart_rate": "heart-rate.ndjson",
            "sleep": "sleep.ndjson",
        },
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        _write_zip_member(archive, "manifest.json", json.dumps(manifest, separators=(",", ":")))
        for filename, rows in records.items():
            _write_zip_member(
                archive,
                filename,
                "\n".join(json.dumps(row, separators=(",", ":")) for row in rows),
            )
    return buffer.getvalue()


def _write_zip_member(archive: zipfile.ZipFile, name: str, payload: str) -> None:
    info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    archive.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def _local_instant(local_day: date, hour: int, offset_seconds: int) -> datetime:
    return datetime(
        local_day.year,
        local_day.month,
        local_day.day,
        hour,
        tzinfo=timezone(timedelta(seconds=offset_seconds)),
    )


def _deterministic_id(*parts: object) -> uuid.UUID:
    joined = "\x00".join(str(part) for part in parts)
    return uuid.uuid5(DEMO_UUID_NAMESPACE, f"{DEMO_SEED_VERSION}\x00{joined}")
