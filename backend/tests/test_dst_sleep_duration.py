from __future__ import annotations

import csv
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO, StringIO

from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from app.exports import claim_next_export_job, process_claimed_export_job
from app.models import MetricName, ProvenanceKind, SleepSessionRevision
from app.normalization import SleepSession, SleepStage
from app.publication import publish_contribution, sleep_minutes
from app.storage import PrivateStorage

from .conftest import (
    PASSWORD,
    create_participant,
    create_study,
    create_user,
    grant_researcher,
    login,
)
from .test_publication import _claim, _contribution


def _stage_only_sleep(
    *,
    local_day: date,
    source_key: str,
    start: datetime,
    end: datetime,
    boundaries: tuple[datetime, ...],
    start_offset_seconds: int,
    end_offset_seconds: int,
) -> SleepSession:
    stages = tuple(
        SleepStage(
            start_time_utc=stage_start,
            end_time_utc=stage_end,
            start_offset_seconds=start_offset_seconds,
            end_offset_seconds=end_offset_seconds,
            stage_type=("light", "deep", "rem")[index % 3],
        )
        for index, (stage_start, stage_end) in enumerate(
            zip(boundaries, boundaries[1:], strict=False)
        )
    )
    return SleepSession(
        start_time_utc=start,
        end_time_utc=end,
        start_offset_seconds=start_offset_seconds,
        end_offset_seconds=end_offset_seconds,
        end_local_date=local_day,
        sleep_type="stages",
        processed=True,
        stages_status="available",
        source_key=source_key,
        source_revision=1,
        source_origin="dst-fixture",
        stages=stages,
        summary=None,
    )


def _decimal(value: object) -> Decimal:
    return Decimal(str(value))


def test_sleep_duration_uses_utc_instants_across_dst_for_api_detail_and_export(
    app, client, tmp_path
) -> None:
    """A PostgreSQL LA session must not turn elapsed DST stages into wall-clock durations."""

    spring_day = date(2026, 3, 8)
    fall_day = date(2026, 11, 1)
    spring = _stage_only_sleep(
        local_day=spring_day,
        source_key="spring-forward",
        start=datetime(2026, 3, 8, 8, tzinfo=UTC),
        end=datetime(2026, 3, 8, 14, tzinfo=UTC),
        boundaries=(
            datetime(2026, 3, 8, 8, tzinfo=UTC),
            datetime(2026, 3, 8, 10, tzinfo=UTC),
            datetime(2026, 3, 8, 12, tzinfo=UTC),
            datetime(2026, 3, 8, 14, tzinfo=UTC),
        ),
        start_offset_seconds=-28_800,
        end_offset_seconds=-25_200,
    )
    fall = _stage_only_sleep(
        local_day=fall_day,
        source_key="fall-back",
        start=datetime(2026, 11, 1, 8, tzinfo=UTC),
        end=datetime(2026, 11, 1, 10, tzinfo=UTC),
        boundaries=(
            datetime(2026, 11, 1, 8, tzinfo=UTC),
            datetime(2026, 11, 1, 9, tzinfo=UTC),
            datetime(2026, 11, 1, 10, tzinfo=UTC),
        ),
        start_offset_seconds=-25_200,
        end_offset_seconds=-28_800,
    )
    storage = PrivateStorage(tmp_path)
    with app.state.session_factory() as db:
        study = create_study(db, "DSTELAPSED")
        researcher = create_user(db, "dst-researcher@example.test")
        patient = create_user(db, "dst-patient@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-DST")
        for item in (spring, fall):
            claim = _claim(db, participant.id, storage, item.source_key)
            publish_contribution(
                db,
                storage,
                claim,
                _contribution(sleep=(item,)),
                provenance=ProvenanceKind.UPLOAD,
            )
        db.commit()

    # This is a real psycopg/PostgreSQL round trip.  A ZoneInfo object from a
    # non-UTC session otherwise applies Python wall-clock arithmetic across DST.
    with app.state.session_factory() as db:
        assert db.scalar(text("SHOW TIME ZONE")) == "UTC"
        db.execute(text("SET LOCAL TIME ZONE 'America/Los_Angeles'"))
        revisions = db.scalars(
            select(SleepSessionRevision)
            .where(SleepSessionRevision.participant_id == participant.id)
            .options(selectinload(SleepSessionRevision.stages))
            .order_by(SleepSessionRevision.source_key)
        ).all()
        durations = {revision.source_key: sleep_minutes(revision) for revision in revisions}
        assert durations == {
            "fall-back": Decimal("120.0000"),
            "spring-forward": Decimal("360.0000"),
        }
        db.commit()

    patient_headers = login(client, patient.email, PASSWORD)
    patient_daily = client.get(
        "/api/patient/data/daily",
        headers=patient_headers,
        params={"start_date": spring_day.isoformat(), "end_date": spring_day.isoformat()},
    )
    assert patient_daily.status_code == 200, patient_daily.text
    assert _decimal(patient_daily.json()["rows"][0]["value_decimal"]) == Decimal("360.0000")
    patient_detail = client.get(
        "/api/patient/data/sleep",
        headers=patient_headers,
        params={"start_date": spring_day.isoformat(), "end_date": spring_day.isoformat()},
    )
    assert patient_detail.status_code == 200, patient_detail.text
    assert _decimal(patient_detail.json()["rows"][0]["asleep_minutes"]) == Decimal("360.0000")

    client.post("/api/auth/logout", headers=patient_headers)
    researcher_headers = login(client, researcher.email, PASSWORD)
    research_detail = client.get(
        f"/api/research/studies/{study.id}/participants/{participant.id}/sleep",
        headers=researcher_headers,
        params={"start_date": spring_day.isoformat(), "end_date": spring_day.isoformat()},
    )
    assert research_detail.status_code == 200, research_detail.text
    assert _decimal(research_detail.json()["rows"][0]["asleep_minutes"]) == Decimal("360.0000")
    created = client.post(
        f"/api/research/studies/{study.id}/exports",
        headers=researcher_headers,
        json={
            "participant_ids": [str(participant.id)],
            "start_date": spring_day.isoformat(),
            "end_date": spring_day.isoformat(),
            "measures": [MetricName.SLEEP.value],
            "resolution": "detail",
        },
    )
    assert created.status_code == 202, created.text
    export_id = created.json()["id"]

    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()
    result = process_claimed_export_job(
        app.state.session_factory,
        PrivateStorage(app.state.settings.private_storage_root),
        claim,
    )
    assert result.status is not None
    download = client.get(f"/api/research/exports/{export_id}/download", headers=researcher_headers)
    assert download.status_code == 200, download.text
    with zipfile.ZipFile(BytesIO(download.content)) as archive:
        daily = list(csv.DictReader(StringIO(archive.read("daily.csv").decode())))
        sessions = list(csv.DictReader(StringIO(archive.read("sleep-sessions.csv").decode())))
    assert _decimal(daily[0]["value_decimal"]) == Decimal("360.0000")
    assert _decimal(sessions[0]["asleep_minutes"]) == Decimal("360.0000")
