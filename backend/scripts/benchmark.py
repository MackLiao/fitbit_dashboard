#!/usr/bin/env python3
"""Run the reproducible local Fieldwork Stage 3 benchmark.

The runner never clears a database or private-storage directory.  Give it a
new, empty PostgreSQL database and an empty workspace-backed private root.  It
applies the checked-in migrations, creates the deterministic nonproduction
demo, then records actual query and durable-export timings in JSON.
"""

from __future__ import annotations

# The script deliberately establishes the backend import root before app imports.
# ruff: noqa: E402
import argparse
import json
import os
import platform
import sys
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any, TypeVar

import pyarrow
import sqlalchemy
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url

from alembic import command

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings
from app.db import create_database_engine, create_session_factory
from app.demo import (
    DEMO_ANCHOR_END,
    DEMO_HISTORY_START,
    DEMO_RAW_PARTICIPANT_COUNT,
    DEMO_RAW_WINDOW_DAYS,
    DEMO_USERS,
    seed_demo,
)
from app.exports import claim_next_export_job, create_export_job, process_claimed_export_job
from app.models import (
    CurrentDailySummary,
    CurrentDatasetPartition,
    CurrentSleepSession,
    DatasetPartition,
    Enrollment,
    ExportJob,
    ExportResolution,
    JobStatus,
    MetricName,
    Participant,
    SleepStageRevision,
    Study,
    User,
)
from app.research import cohort_coverage, daily_trends, intraday_heart_rate
from app.storage import PrivateStorage

T = TypeVar("T")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Seed and measure the local Fieldwork Stage 3 benchmark."
    )
    parser.add_argument(
        "--database-url",
        required=True,
        help="A new, empty PostgreSQL database URL. This runner never drops data.",
    )
    parser.add_argument(
        "--private-storage-root",
        type=Path,
        default=BACKEND_ROOT / ".local/benchmark-private",
        help="An empty private artifact/data root owned by this benchmark.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BACKEND_ROOT / ".local/benchmark/report.json",
        help="Where to write the JSON evidence report.",
    )
    return parser


def _upgrade(database_url: str) -> None:
    """Apply migrations to the named benchmark database without shelling out."""

    previous_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        config = Config(str(BACKEND_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
        command.upgrade(config, "head")
    finally:
        if previous_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_url


def _require_empty_database(session_factory: Any) -> None:
    with session_factory() as db:
        study_count = int(db.scalar(select(func.count()).select_from(Study)) or 0)
        if study_count:
            raise RuntimeError(
                "The supplied benchmark database already has studies; choose a new empty database."
            )


def _require_empty_storage(root: Path) -> Path:
    resolved = root.expanduser().resolve()
    if resolved.exists() and any(resolved.iterdir()):
        raise RuntimeError(
            "The supplied private storage root is not empty; choose a new empty directory."
        )
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _measure(operation: Callable[[], T]) -> tuple[T, float]:
    started = time.perf_counter()
    result = operation()
    return result, round(time.perf_counter() - started, 6)


def _safe_database_url(database_url: str) -> str:
    """Keep a reproducibility hint without writing a database password to JSON."""

    return make_url(database_url).render_as_string(hide_password=True)


def _primary_scope(session_factory: Any) -> tuple[Study, User, list[Participant]]:
    with session_factory() as db:
        study = db.scalar(select(Study).where(Study.code == "DEMO"))
        researcher = db.scalar(select(User).where(User.email == DEMO_USERS["researcher"]))
        if study is None or researcher is None:
            raise RuntimeError("The demo seed did not create its primary study and researcher.")
        participants = list(
            db.scalars(
                select(Participant)
                .join(Enrollment, Enrollment.participant_id == Participant.id)
                .where(Enrollment.study_id == study.id)
                .order_by(Participant.participant_code)
            )
        )
        if len(participants) != 100:
            raise RuntimeError("The full benchmark requires exactly 100 primary demo participants.")
        return study, researcher, participants


def _measure_cohort_coverage(
    session_factory: Any,
    *,
    study_id: Any,
    researcher_id: Any,
    participant_ids: tuple[Any, ...],
) -> tuple[int, int]:
    with session_factory() as db:
        researcher = db.get(User, researcher_id)
        if researcher is None:
            raise RuntimeError("The demo researcher disappeared.")
        rows = cohort_coverage(
            db,
            researcher,
            study_id,
            participant_ids=participant_ids,
            start_date=DEMO_ANCHOR_END - timedelta(days=6),
            end_date=DEMO_ANCHOR_END,
        )
        return len(rows), sum(len(row.coverage) for row in rows)


def _measure_daily_query(
    session_factory: Any,
    *,
    study_id: Any,
    researcher_id: Any,
    participant_id: Any,
) -> int:
    with session_factory() as db:
        researcher = db.get(User, researcher_id)
        if researcher is None:
            raise RuntimeError("The demo researcher disappeared.")
        return len(
            daily_trends(
                db,
                researcher,
                participant_id,
                study_id=study_id,
                start_date=DEMO_HISTORY_START,
                end_date=DEMO_ANCHOR_END,
            )
        )


def _measure_intraday_query(
    session_factory: Any,
    storage: PrivateStorage,
    *,
    study_id: Any,
    researcher_id: Any,
    participant_id: Any,
) -> tuple[int, int, str]:
    with session_factory() as db:
        researcher = db.get(User, researcher_id)
        if researcher is None:
            raise RuntimeError("The demo researcher disappeared.")
        series = intraday_heart_rate(
            db,
            storage,
            researcher,
            participant_id,
            study_id=study_id,
            local_date=DEMO_ANCHOR_END,
        )
        return len(series.rows), series.original_observation_count, series.aggregation


def _run_export(
    session_factory: Any,
    storage: PrivateStorage,
    *,
    study_id: Any,
    researcher_id: Any,
    participant_ids: tuple[Any, ...],
    start_date: Any,
    end_date: Any,
    resolution: ExportResolution,
) -> dict[str, Any]:
    with session_factory() as db:
        researcher = db.get(User, researcher_id)
        if researcher is None:
            raise RuntimeError("The demo researcher disappeared.")
        job = create_export_job(
            db,
            researcher,
            study_id,
            participant_ids=participant_ids,
            start_date=start_date,
            end_date=end_date,
            measures=(MetricName.STEPS, MetricName.HEART_RATE, MetricName.SLEEP),
            resolution=resolution,
        )
        job_id = job.id
        db.commit()
    with session_factory() as db:
        claim = claim_next_export_job(db)
        if claim is None or claim.job_id != job_id:
            raise RuntimeError("The benchmark export job could not be claimed.")
        db.commit()
    result = process_claimed_export_job(session_factory, storage, claim)
    with session_factory() as db:
        job = db.get(ExportJob, job_id)
        if job is None or result.status != JobStatus.SUCCEEDED or job.status != JobStatus.SUCCEEDED:
            raise RuntimeError(f"The benchmark export failed: {result.failure_code or 'unknown'}")
        if job.artifact_digest is None or job.artifact_size_bytes is None:
            raise RuntimeError("The completed benchmark export has no immutable artifact metadata.")
        return {
            "export_id": str(job.id),
            "snapshot_at": job.snapshot_at.isoformat() if job.snapshot_at else None,
            "artifact_sha256": job.artifact_digest,
            "artifact_bytes": job.artifact_size_bytes,
            "rows_by_file": job.result_counts,
            "warnings": job.warnings,
        }


def _database_counts(session_factory: Any, participant_ids: tuple[Any, ...]) -> dict[str, int]:
    with session_factory() as db:
        current_summary_rows = int(
            db.scalar(
                select(func.count())
                .select_from(CurrentDailySummary)
                .where(CurrentDailySummary.participant_id.in_(participant_ids))
            )
            or 0
        )
        raw_partition_rows = int(
            db.scalar(
                select(func.coalesce(func.sum(DatasetPartition.row_count), 0))
                .select_from(CurrentDatasetPartition)
                .join(DatasetPartition, DatasetPartition.id == CurrentDatasetPartition.partition_id)
                .where(CurrentDatasetPartition.participant_id.in_(participant_ids))
            )
            or 0
        )
        current_sleep_sessions = int(
            db.scalar(
                select(func.count())
                .select_from(CurrentSleepSession)
                .where(CurrentSleepSession.participant_id.in_(participant_ids))
            )
            or 0
        )
        current_sleep_stages = int(
            db.scalar(
                select(func.count())
                .select_from(CurrentSleepSession)
                .join(
                    SleepStageRevision,
                    SleepStageRevision.session_revision_id
                    == CurrentSleepSession.session_revision_id,
                )
                .where(CurrentSleepSession.participant_id.in_(participant_ids))
            )
            or 0
        )
        database_bytes = int(db.scalar(text("select pg_database_size(current_database())")) or 0)
        return {
            "current_daily_summary_rows": current_summary_rows,
            "current_raw_partition_observation_rows": raw_partition_rows,
            "current_sleep_session_rows": current_sleep_sessions,
            "current_sleep_stage_rows": current_sleep_stages,
            "database_bytes": database_bytes,
        }


def _runtime_metadata(session_factory: Any) -> dict[str, str]:
    with session_factory() as db:
        return {
            "python": platform.python_version(),
            "sqlalchemy": sqlalchemy.__version__,
            "pyarrow": pyarrow.__version__,
            "postgresql_server_version": str(db.scalar(text("show server_version"))),
            "postgresql_server_banner": str(db.scalar(text("select version()"))),
        }


def run(args: argparse.Namespace) -> dict[str, Any]:
    storage_root = _require_empty_storage(args.private_storage_root)
    _upgrade(args.database_url)
    settings = Settings(
        app_env="development",
        demo_mode=True,
        database_url=args.database_url,
        private_storage_root=storage_root,
    )
    engine = create_database_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        _require_empty_database(session_factory)
        storage = PrivateStorage(storage_root)
        seed_report, seed_seconds = _measure(lambda: seed_demo(settings))
        study, researcher, participants = _primary_scope(session_factory)
        participant_ids = tuple(participant.id for participant in participants)
        raw_participant_ids = participant_ids[:DEMO_RAW_PARTICIPANT_COUNT]
        patient = participants[0]

        coverage_first, coverage_first_seconds = _measure(
            lambda: _measure_cohort_coverage(
                session_factory,
                study_id=study.id,
                researcher_id=researcher.id,
                participant_ids=raw_participant_ids,
            )
        )
        coverage_warm, coverage_warm_seconds = _measure(
            lambda: _measure_cohort_coverage(
                session_factory,
                study_id=study.id,
                researcher_id=researcher.id,
                participant_ids=raw_participant_ids,
            )
        )
        daily_rows, daily_first_seconds = _measure(
            lambda: _measure_daily_query(
                session_factory,
                study_id=study.id,
                researcher_id=researcher.id,
                participant_id=patient.id,
            )
        )
        daily_warm_rows, daily_warm_seconds = _measure(
            lambda: _measure_daily_query(
                session_factory,
                study_id=study.id,
                researcher_id=researcher.id,
                participant_id=patient.id,
            )
        )
        intraday_first, intraday_first_seconds = _measure(
            lambda: _measure_intraday_query(
                session_factory,
                storage,
                study_id=study.id,
                researcher_id=researcher.id,
                participant_id=patient.id,
            )
        )
        intraday_warm, intraday_warm_seconds = _measure(
            lambda: _measure_intraday_query(
                session_factory,
                storage,
                study_id=study.id,
                researcher_id=researcher.id,
                participant_id=patient.id,
            )
        )
        daily_export, daily_export_seconds = _measure(
            lambda: _run_export(
                session_factory,
                storage,
                study_id=study.id,
                researcher_id=researcher.id,
                participant_ids=participant_ids,
                start_date=DEMO_HISTORY_START,
                end_date=DEMO_ANCHOR_END,
                resolution=ExportResolution.DAILY,
            )
        )
        detail_export, detail_export_seconds = _measure(
            lambda: _run_export(
                session_factory,
                storage,
                study_id=study.id,
                researcher_id=researcher.id,
                participant_ids=raw_participant_ids,
                start_date=DEMO_ANCHOR_END - timedelta(days=6),
                end_date=DEMO_ANCHOR_END,
                resolution=ExportResolution.DETAIL,
            )
        )
        report = {
            "benchmark": "fieldwork-stage3-v1",
            "database_url": _safe_database_url(args.database_url),
            "private_storage_root": str(storage_root),
            "runtime": _runtime_metadata(session_factory),
            "conditions": {
                "first_process": (
                    "One new Python process seeded a new migrated database, then made each first "
                    "read in a new SQLAlchemy Session."
                ),
                "warm_same_process": (
                    "The warm readings repeat the same operation immediately in the same process; "
                    "they are not a controlled database-cache benchmark."
                ),
                "cache_control": (
                    "The runner does not flush host, filesystem, PostgreSQL, or Python caches. "
                    "The first readings do not prove cold-disk performance."
                ),
            },
            "demo_seed": {
                "duration_seconds": seed_seconds,
                "seed_version": seed_report.seed_version,
                "anchor_start_date": seed_report.anchor_start_date.isoformat(),
                "anchor_end_date": seed_report.anchor_end_date.isoformat(),
                "calendar_days": seed_report.calendar_days,
                "primary_participants": seed_report.primary_participants,
                "secondary_fixture_participants": seed_report.secondary_fixture_participants,
                "daily_summary_rows_seeded": seed_report.daily_summary_rows_seeded,
                "raw_windows_seeded": seed_report.raw_windows_seeded,
                "raw_observation_rows_seeded": seed_report.raw_observation_rows,
            },
            "database_counts": _database_counts(session_factory, participant_ids),
            "recent_cohort_coverage": {
                "participants": len(raw_participant_ids),
                "inclusive_dates": {
                    "start": (DEMO_ANCHOR_END - timedelta(days=6)).isoformat(),
                    "end": DEMO_ANCHOR_END.isoformat(),
                },
                "coverage_objects": coverage_first[0],
                "metric_coverage_rows": coverage_first[1],
                "first_seconds": coverage_first_seconds,
                "warm_seconds": coverage_warm_seconds,
                "warm_matches_first": coverage_warm == coverage_first,
            },
            "full_history_daily_query": {
                "participant_code": patient.participant_code,
                "inclusive_dates": {
                    "start": DEMO_HISTORY_START.isoformat(),
                    "end": DEMO_ANCHOR_END.isoformat(),
                },
                "rows": daily_rows,
                "first_seconds": daily_first_seconds,
                "warm_seconds": daily_warm_seconds,
                "warm_matches_first": daily_warm_rows == daily_rows,
            },
            "bounded_intraday_heart_rate": {
                "participant_code": patient.participant_code,
                "local_date": DEMO_ANCHOR_END.isoformat(),
                "returned_points": intraday_first[0],
                "original_observation_count": intraday_first[1],
                "aggregation": intraday_first[2],
                "first_seconds": intraday_first_seconds,
                "warm_seconds": intraday_warm_seconds,
                "warm_matches_first": intraday_warm == intraday_first,
            },
            "exports": {
                "full_cohort_daily": {
                    "participants": len(participant_ids),
                    "calendar_days": (DEMO_ANCHOR_END - DEMO_HISTORY_START).days + 1,
                    "measures": [metric.value for metric in MetricName],
                    "duration_seconds": daily_export_seconds,
                    **daily_export,
                },
                "recent_raw_detail": {
                    "participants": len(raw_participant_ids),
                    "calendar_days": DEMO_RAW_WINDOW_DAYS,
                    "measures": [metric.value for metric in MetricName],
                    "duration_seconds": detail_export_seconds,
                    **detail_export,
                },
            },
            "scope_limit": (
                "This is synthetic local data. It does not demonstrate Google/Takeout support, "
                "container or remote deployment, or continuous second-resolution heart-rate "
                "capacity for 100 people over three years."
            ),
        }
        return report
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    report = run(args)
    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
