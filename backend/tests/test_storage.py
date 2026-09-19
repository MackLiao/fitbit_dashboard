from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from stat import S_IMODE

import pytest

from app.normalization import HeartRateSample, StepInterval
from app.storage import PrivateStorage, StoragePathError


def test_private_storage_uses_server_generated_relative_paths_and_rejects_escape(tmp_path) -> None:
    storage = PrivateStorage(tmp_path)

    stored = storage.write_raw(b"synthetic archive", suffix=".zip")

    assert stored.relative_path.startswith("raw/")
    assert not stored.relative_path.startswith("/")
    assert storage.read_bytes(stored.relative_path) == b"synthetic archive"
    with pytest.raises(StoragePathError, match="relative"):
        storage.read_bytes("../outside")


def test_private_storage_writes_typed_compressed_parquet_for_steps_and_heart_rate(tmp_path) -> None:
    storage = PrivateStorage(tmp_path)
    participant_id = uuid.uuid4()
    local_day = date(2026, 3, 8)
    step = StepInterval(
        start_time_utc=datetime(2026, 3, 8, 16, tzinfo=UTC),
        end_time_utc=datetime(2026, 3, 8, 16, 30, tzinfo=UTC),
        start_offset_seconds=-25_200,
        end_offset_seconds=-25_200,
        local_date=local_day,
        count=0,
        source_key="zero-walk",
        source_revision=1,
        source_origin="fixture",
    )
    heart_rate = HeartRateSample(
        sample_time_utc=datetime(2026, 3, 8, 16, 10, tzinfo=UTC),
        offset_seconds=-25_200,
        local_date=local_day,
        beats_per_minute=71,
        source_key="sample-1",
        source_revision=1,
        source_origin="fixture",
    )

    steps = storage.write_partition(participant_id, "steps", local_day, [step])
    heart_rate_partition = storage.write_partition(
        participant_id, "heart_rate", local_day, [heart_rate]
    )

    step_table = storage.read_parquet(steps.relative_path)
    hr_table = storage.read_parquet(heart_rate_partition.relative_path)
    assert step_table.schema.field("count").type.bit_width == 64
    assert step_table.column("count").to_pylist() == [0]
    assert step_table.column("start_time_utc").to_pylist()[0] == step.start_time_utc
    assert hr_table.schema.field("beats_per_minute").type.bit_width == 64
    assert hr_table.column("beats_per_minute").to_pylist() == [71]


def test_private_storage_creates_application_owned_files_and_directories_with_private_modes(
    tmp_path,
) -> None:
    root = tmp_path / "operator-parent" / "fieldwork-private"
    previous_umask = __import__("os").umask(0)
    try:
        storage = PrivateStorage(root)
        raw = storage.write_raw(b"private", suffix=".zip")
        exported = storage.write_export(b"private export", suffix=".csv")
        partition = storage.write_partition(
            uuid.uuid4(),
            "steps",
            date(2026, 3, 8),
            [
                StepInterval(
                    start_time_utc=datetime(2026, 3, 8, 10, tzinfo=UTC),
                    end_time_utc=datetime(2026, 3, 8, 11, tzinfo=UTC),
                    start_offset_seconds=0,
                    end_offset_seconds=0,
                    local_date=date(2026, 3, 8),
                    count=1,
                    source_key="mode-check",
                    source_revision=1,
                    source_origin="fixture",
                )
            ],
        )
    finally:
        __import__("os").umask(previous_umask)

    raw_path = root / Path(raw.relative_path)
    export_path = root / Path(exported.relative_path)
    partition_path = root / Path(partition.relative_path)
    assert S_IMODE(root.parent.stat().st_mode) == 0o700
    assert S_IMODE(root.stat().st_mode) == 0o700
    assert S_IMODE(raw_path.parent.stat().st_mode) == 0o700
    assert S_IMODE(export_path.parent.stat().st_mode) == 0o700
    assert S_IMODE(partition_path.parent.stat().st_mode) == 0o700
    assert S_IMODE(raw_path.stat().st_mode) == 0o600
    assert S_IMODE(export_path.stat().st_mode) == 0o600
    assert S_IMODE(partition_path.stat().st_mode) == 0o600
