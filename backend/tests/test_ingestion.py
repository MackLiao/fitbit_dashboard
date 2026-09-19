from __future__ import annotations

import io
import json
import stat
import struct
import zipfile

import pytest

from app.ingestion import ArchiveFormatError, ArchiveLimits, parse_synthetic_archive


def _archive(
    *,
    steps: list[dict] | None = None,
    heart_rate: list[dict] | None = None,
    sleep: list[dict] | None = None,
    names: dict[str, str] | None = None,
    compression: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    files = names or {
        "steps": "steps.ndjson",
        "heart_rate": "heart-rate.ndjson",
        "sleep": "sleep.ndjson",
    }
    manifest = {
        "format": "fitbit-research-export/v1",
        "synthetic": True,
        "source": "fieldwork-test-fixture",
        "files": files,
    }
    contents = {
        files["steps"]: steps or [],
        files["heart_rate"]: heart_rate or [],
        files["sleep"]: sleep or [],
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name, records in contents.items():
            archive.writestr(name, "\n".join(json.dumps(record) for record in records))
    return buffer.getvalue()


def _corrupt_central_directory_crc(payload: bytes, member_name: str) -> bytes:
    """Change one central-directory CRC without changing a member payload."""

    archive = bytearray(payload)
    offset = 0
    while True:
        offset = archive.index(b"PK\x01\x02", offset)
        name_length = struct.unpack_from("<H", archive, offset + 28)[0]
        extra_length = struct.unpack_from("<H", archive, offset + 30)[0]
        comment_length = struct.unpack_from("<H", archive, offset + 32)[0]
        name_start = offset + 46
        name = bytes(archive[name_start : name_start + name_length]).decode("utf-8")
        if name == member_name:
            crc = struct.unpack_from("<I", archive, offset + 16)[0]
            struct.pack_into("<I", archive, offset + 16, crc ^ 1)
            return bytes(archive)
        offset = name_start + name_length + extra_length + comment_length


def _archive_with_manifest_bytes(manifest: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", manifest)
        archive.writestr("steps.ndjson", "")
        archive.writestr("heart-rate.ndjson", "")
        archive.writestr("sleep.ndjson", "")
    return buffer.getvalue()


def _step(*, count: int = 0) -> dict:
    return {
        "start_time": "2026-03-08T01:30:00-08:00",
        "end_time": "2026-03-08T03:30:00-07:00",
        "start_utc_offset_seconds": -28_800,
        "end_utc_offset_seconds": -25_200,
        "count": count,
        "source_key": "walk-001",
        "source_revision": 4,
    }


def _heart_rate() -> dict:
    return {
        "sample_time": "2026-11-01T01:30:00-07:00",
        "utc_offset_seconds": -25_200,
        "beats_per_minute": 72,
        "source_key": "hr-before-fallback",
        "source_revision": 1,
    }


def _sleep() -> dict:
    return {
        "start_time": "2026-11-01T00:30:00-07:00",
        "end_time": "2026-11-01T01:30:00-08:00",
        "start_utc_offset_seconds": -25_200,
        "end_utc_offset_seconds": -28_800,
        "sleep_type": "stages",
        "processed": True,
        "stages_status": "available",
        "source_key": "sleep-001",
        "source_revision": 2,
        "stages": [
            {
                "start_time": "2026-11-01T00:30:00-07:00",
                "end_time": "2026-11-01T01:00:00-07:00",
                "start_utc_offset_seconds": -25_200,
                "end_utc_offset_seconds": -25_200,
                "stage_type": "light",
            },
            {
                "start_time": "2026-11-01T01:00:00-07:00",
                "end_time": "2026-11-01T01:30:00-08:00",
                "start_utc_offset_seconds": -25_200,
                "end_utc_offset_seconds": -28_800,
                "stage_type": "deep",
            },
        ],
    }


def test_archive_parser_preserves_recorded_zero_offsets_and_distinct_repeated_hours() -> None:
    contribution = parse_synthetic_archive(
        _archive(steps=[_step()], heart_rate=[_heart_rate()], sleep=[_sleep()])
    )

    assert contribution.source_label == "fieldwork-test-fixture"
    assert contribution.steps[0].count == 0
    assert contribution.steps[0].local_date.isoformat() == "2026-03-08"
    assert contribution.steps[0].start_offset_seconds == -28_800
    assert contribution.heart_rate[0].sample_time_utc.isoformat() == "2026-11-01T08:30:00+00:00"
    assert contribution.sleep_sessions[0].end_local_date.isoformat() == "2026-11-01"
    assert contribution.sleep_sessions[0].stages[0].start_time_utc != (
        contribution.sleep_sessions[0].stages[1].start_time_utc
    )


def test_archive_parser_accepts_utc_zero_offset_and_rejects_int64_overflow() -> None:
    utc_step = {
        "start_time": "2026-03-08T01:30:00Z",
        "end_time": "2026-03-08T02:30:00Z",
        "start_utc_offset_seconds": 0,
        "end_utc_offset_seconds": 0,
        "count": 3,
        "source_key": "utc-walk",
        "source_revision": 1,
    }
    parsed = parse_synthetic_archive(_archive(steps=[utc_step]))
    assert parsed.steps[0].start_offset_seconds == 0
    assert parsed.steps[0].end_offset_seconds == 0

    too_large_count = dict(utc_step, count=2**63)
    with pytest.raises(ArchiveFormatError, match="count must be a non-negative 64-bit integer"):
        parse_synthetic_archive(_archive(steps=[too_large_count]))

    too_large_revision = dict(utc_step, source_revision=2**63)
    with pytest.raises(
        ArchiveFormatError, match="source_revision must be a non-negative 64-bit integer"
    ):
        parse_synthetic_archive(_archive(steps=[too_large_revision]))


def test_archive_parser_rejects_intervals_beyond_the_bounded_reconciliation_window() -> None:
    long_step = {
        "start_time": "2026-03-08T00:00:00Z",
        "end_time": "2026-03-09T12:00:01Z",
        "start_utc_offset_seconds": 0,
        "end_utc_offset_seconds": 0,
        "count": 3,
    }
    with pytest.raises(ArchiveFormatError, match="supported 36-hour duration"):
        parse_synthetic_archive(_archive(steps=[long_step]))

    long_sleep = {
        "start_time": "2026-03-08T00:00:00Z",
        "end_time": "2026-03-09T12:00:01Z",
        "start_utc_offset_seconds": 0,
        "end_utc_offset_seconds": 0,
        "sleep_type": "classic",
        "processed": True,
        "stages_status": "unavailable",
    }
    with pytest.raises(ArchiveFormatError, match="supported 36-hour duration"):
        parse_synthetic_archive(_archive(sleep=[long_sleep]))


def test_archive_parser_requires_the_documented_fixed_measurement_member_names() -> None:
    with pytest.raises(ArchiveFormatError, match="documented fixed member names"):
        parse_synthetic_archive(
            _archive(
                names={
                    "steps": "custom-steps.ndjson",
                    "heart_rate": "heart-rate.ndjson",
                    "sleep": "sleep.ndjson",
                }
            )
        )


@pytest.mark.parametrize(
    ("member_name", "expected"),
    [
        ("../steps.ndjson", "unsafe member"),
        ("\\steps.ndjson", "unsafe member"),
        ("/steps.ndjson", "unsafe member"),
    ],
)
def test_archive_parser_rejects_unsafe_member_names(member_name: str, expected: str) -> None:
    with pytest.raises(ArchiveFormatError, match=expected):
        parse_synthetic_archive(
            _archive(
                names={"steps": member_name, "heart_rate": "hr.ndjson", "sleep": "sleep.ndjson"}
            )
        )


def test_archive_parser_rejects_bool_count_and_unknown_format_without_echoing_payload() -> None:
    with pytest.raises(ArchiveFormatError, match="steps.ndjson record 1.*count") as error:
        parse_synthetic_archive(_archive(steps=[_step(count=True)]))

    assert "true" not in str(error.value).lower()

    invalid = io.BytesIO()
    with zipfile.ZipFile(invalid, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"format": "Google Takeout", "files": {}}))
    with pytest.raises(ArchiveFormatError, match="fitbit-research-export/v1"):
        parse_synthetic_archive(invalid.getvalue())


@pytest.mark.parametrize("compression", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
@pytest.mark.parametrize("member_name", ["manifest.json", "steps.ndjson"])
def test_archive_parser_reports_a_corrupt_member_without_zip_internals(
    member_name: str, compression: int
) -> None:
    corrupted = _corrupt_central_directory_crc(
        _archive(steps=[_step()], compression=compression), member_name
    )

    with pytest.raises(
        ArchiveFormatError, match=rf"{member_name}: archive member is corrupt or unreadable"
    ) as error:
        parse_synthetic_archive(corrupted)

    assert "crc" not in str(error.value).lower()


@pytest.mark.parametrize("compression", [zipfile.ZIP_LZMA, zipfile.ZIP_BZIP2])
def test_archive_parser_rejects_unsupported_member_compression(compression: int) -> None:
    with pytest.raises(ArchiveFormatError, match="unsupported ZIP compression"):
        parse_synthetic_archive(_archive(steps=[_step()], compression=compression))


def test_archive_parser_reports_excessively_nested_json_as_a_format_error() -> None:
    deeply_nested = b"[" * 2_000 + b"0" + b"]" * 2_000

    with pytest.raises(
        ArchiveFormatError, match="manifest.json: contains malformed or excessively nested JSON"
    ):
        parse_synthetic_archive(_archive_with_manifest_bytes(deeply_nested))


def test_archive_parser_distinguishes_pending_sleep_from_absent_stage_data() -> None:
    pending = _sleep()
    pending["processed"] = False
    pending["stages_status"] = "pending"
    pending.pop("stages")
    classic = _sleep()
    classic["sleep_type"] = "classic"
    classic["stages_status"] = "unavailable"
    classic.pop("stages")

    parsed = parse_synthetic_archive(_archive(sleep=[pending, classic]))

    assert [session.stages_status for session in parsed.sleep_sessions] == [
        "pending",
        "unavailable",
    ]
    assert all(session.stages == () for session in parsed.sleep_sessions)


def test_archive_parser_rejects_duplicate_and_symlink_members_before_reading_them() -> None:
    duplicate = io.BytesIO()
    with zipfile.ZipFile(duplicate, "w") as archive:
        archive.writestr("manifest.json", "{}")
        archive.writestr("steps.ndjson", "")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("steps.ndjson", "")
    with pytest.raises(ArchiveFormatError, match="duplicate member"):
        parse_synthetic_archive(duplicate.getvalue())

    symlink = io.BytesIO()
    with zipfile.ZipFile(symlink, "w") as archive:
        link = zipfile.ZipInfo("manifest.json")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "target")
    with pytest.raises(ArchiveFormatError, match="symbolic-link"):
        parse_synthetic_archive(symlink.getvalue())


def test_archive_parser_enforces_record_and_line_limits_without_extracting_files() -> None:
    with pytest.raises(ArchiveFormatError, match="record limit"):
        parse_synthetic_archive(
            _archive(steps=[_step(), _step()]), limits=ArchiveLimits(max_records=1)
        )
    with pytest.raises(ArchiveFormatError, match="line exceeds"):
        parse_synthetic_archive(_archive(steps=[_step()]), limits=ArchiveLimits(max_line_bytes=10))
