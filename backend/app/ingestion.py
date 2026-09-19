"""Strict parser and sample generator for the local synthetic archive contract."""

from __future__ import annotations

import hashlib
import io
import json
import stat
import zipfile
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import PurePosixPath
from typing import Any

from app.normalization import (
    MAX_INTERVAL_DURATION,
    HeartRateSample,
    NormalizedContribution,
    SleepSession,
    SleepStage,
    StepInterval,
)

ARCHIVE_FORMAT = "fitbit-research-export/v1"
INT64_MAX = (1 << 63) - 1
_FIXED_FILES = {
    "steps": "steps.ndjson",
    "heart_rate": "heart-rate.ndjson",
    "sleep": "sleep.ndjson",
}
_SUPPORTED_ZIP_COMPRESSION = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_ZIP_MEMBER_READ_ERRORS = (
    EOFError,
    NotImplementedError,
    OSError,
    RuntimeError,
    zipfile.BadZipFile,
    zlib.error,
)


class ArchiveFormatError(ValueError):
    """A safe, actionable error for an unsupported or invalid local archive."""


@dataclass(frozen=True)
class ArchiveLimits:
    max_archive_bytes: int = 16 * 1024 * 1024
    max_members: int = 4
    max_member_bytes: int = 8 * 1024 * 1024
    max_expanded_bytes: int = 24 * 1024 * 1024
    max_line_bytes: int = 64 * 1024
    max_records: int = 100_000
    max_expansion_ratio: int = 200


def _error(member: str, line: int | None, message: str) -> ArchiveFormatError:
    location = member if line is None else f"{member} record {line}"
    return ArchiveFormatError(f"{location}: {message}")


def _json_loads(raw: bytes, *, member: str, line: int | None) -> Any:
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise _error(member, line, "must be UTF-8 JSON") from error
    try:
        return json.loads(
            decoded,
            parse_constant=lambda constant: (_ for _ in ()).throw(
                ValueError(f"invalid JSON constant {constant}")
            ),
        )
    except (RecursionError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise _error(member, line, "contains malformed or excessively nested JSON") from error


def _validate_member_name(name: str) -> None:
    path = PurePosixPath(name)
    if (
        not name
        or "\\" in name
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ArchiveFormatError("archive contains an unsafe member name")


def _validate_zip(data: bytes, limits: ArchiveLimits) -> zipfile.ZipFile:
    if len(data) > limits.max_archive_bytes:
        raise ArchiveFormatError("archive exceeds the supported upload size")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise ArchiveFormatError("archive is not a valid ZIP file") from error

    members = archive.infolist()
    if not members:
        archive.close()
        raise ArchiveFormatError("archive has no members")
    if len(members) > limits.max_members:
        archive.close()
        raise ArchiveFormatError("archive has too many members")

    names: set[str] = set()
    expanded_bytes = 0
    for info in members:
        try:
            _validate_member_name(info.filename)
        except ArchiveFormatError:
            archive.close()
            raise
        if info.is_dir():
            archive.close()
            raise ArchiveFormatError("archive directories are not supported")
        if stat.S_ISLNK((info.external_attr >> 16) & 0o170000):
            archive.close()
            raise ArchiveFormatError("archive contains a symbolic-link member")
        if info.compress_type not in _SUPPORTED_ZIP_COMPRESSION:
            archive.close()
            raise ArchiveFormatError(
                "archive contains unsupported ZIP compression; use stored or deflated members"
            )
        if info.filename in names:
            archive.close()
            raise ArchiveFormatError("archive contains duplicate member names")
        names.add(info.filename)
        if info.file_size > limits.max_member_bytes:
            archive.close()
            raise ArchiveFormatError("archive member exceeds the supported expansion limit")
        expanded_bytes += info.file_size
        if expanded_bytes > limits.max_expanded_bytes:
            archive.close()
            raise ArchiveFormatError("archive exceeds the supported expansion limit")
        if (
            info.file_size
            and info.file_size > max(1, info.compress_size) * limits.max_expansion_ratio
        ):
            archive.close()
            raise ArchiveFormatError("archive member exceeds the supported expansion ratio")
    return archive


def _read_member(archive: zipfile.ZipFile, name: str, limits: ArchiveLimits) -> bytes:
    try:
        info = archive.getinfo(name)
        if info.file_size > limits.max_member_bytes:
            raise ArchiveFormatError(f"{name}: member exceeds the supported expansion limit")
        with archive.open(info, "r") as member:
            payload = member.read(limits.max_member_bytes + 1)
    except _ZIP_MEMBER_READ_ERRORS as error:
        raise ArchiveFormatError(f"{name}: archive member is corrupt or unreadable") from error
    if len(payload) > limits.max_member_bytes:
        raise ArchiveFormatError(f"{name}: member exceeds the supported expansion limit")
    return payload


def _require_object(value: Any, *, member: str, line: int | None) -> dict[str, Any]:
    if type(value) is not dict:
        raise _error(member, line, "must be a JSON object")
    return value


def _reject_unknown_fields(
    record: dict[str, Any], *, allowed: set[str], member: str, line: int | None
) -> None:
    unknown = sorted(set(record).difference(allowed))
    if unknown:
        # Do not reflect an untrusted JSON key into a durable job receipt.
        raise _error(member, line, "contains an unsupported field")


def _required_string(record: dict[str, Any], name: str, *, member: str, line: int | None) -> str:
    value = record.get(name)
    if type(value) is not str or not value or len(value) > 512:
        raise _error(member, line, f"{name} must be a non-empty string")
    return value


def _optional_source_key(record: dict[str, Any], fallback: str, *, member: str, line: int) -> str:
    if "source_key" not in record:
        return fallback
    return _required_string(record, "source_key", member=member, line=line)


def _source_revision(record: dict[str, Any], *, member: str, line: int) -> int:
    value = record.get("source_revision", 0)
    if type(value) is not int or not 0 <= value <= INT64_MAX:
        raise _error(member, line, "source_revision must be a non-negative 64-bit integer")
    return value


def _integer(record: dict[str, Any], name: str, *, member: str, line: int) -> int:
    value = record.get(name)
    if type(value) is not int or not 0 <= value <= INT64_MAX:
        raise _error(member, line, f"{name} must be a non-negative 64-bit integer")
    return value


def _offset(record: dict[str, Any], name: str, instant: datetime, *, member: str, line: int) -> int:
    value = record.get(name)
    if type(value) is not int or not -64_800 <= value <= 64_800:
        raise _error(member, line, f"{name} must be an offset in seconds")
    actual_offset = instant.utcoffset()
    actual = int(actual_offset.total_seconds()) if actual_offset is not None else None
    if actual != value:
        raise _error(member, line, f"{name} does not match the timestamp offset")
    return value


def _aware_time(record: dict[str, Any], name: str, *, member: str, line: int) -> datetime:
    value = _required_string(record, name, member=member, line=line)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise _error(member, line, f"{name} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _error(member, line, f"{name} must include an offset")
    return parsed


def _parse_summary(record: dict[str, Any], *, member: str, line: int) -> dict[str, int] | None:
    if "summary" not in record:
        return None
    summary = _require_object(record["summary"], member=member, line=line)
    allowed = {"duration_minutes", "asleep_minutes", "awake_minutes"}
    _reject_unknown_fields(summary, allowed=allowed, member=member, line=line)
    return {name: _integer(summary, name, member=member, line=line) for name in summary}


def _parse_steps(records: list[dict[str, Any]], source_label: str) -> tuple[StepInterval, ...]:
    result: list[StepInterval] = []
    allowed = {
        "start_time",
        "end_time",
        "start_utc_offset_seconds",
        "end_utc_offset_seconds",
        "count",
        "source_key",
        "source_revision",
    }
    for line, record in enumerate(records, 1):
        member = "steps.ndjson"
        _reject_unknown_fields(record, allowed=allowed, member=member, line=line)
        start = _aware_time(record, "start_time", member=member, line=line)
        end = _aware_time(record, "end_time", member=member, line=line)
        start_utc = start.astimezone(UTC)
        end_utc = end.astimezone(UTC)
        if end_utc <= start_utc:
            raise _error(member, line, "end_time must be after start_time")
        if end_utc - start_utc > MAX_INTERVAL_DURATION:
            raise _error(member, line, "interval exceeds the supported 36-hour duration")
        start_offset = _offset(record, "start_utc_offset_seconds", start, member=member, line=line)
        end_offset = _offset(record, "end_utc_offset_seconds", end, member=member, line=line)
        count = _integer(record, "count", member=member, line=line)
        fallback = f"steps:{start_utc.isoformat()}:{end_utc.isoformat()}:{count}"
        result.append(
            StepInterval(
                start_time_utc=start_utc,
                end_time_utc=end_utc,
                start_offset_seconds=start_offset,
                end_offset_seconds=end_offset,
                local_date=start.date(),
                count=count,
                source_key=_optional_source_key(record, fallback, member=member, line=line),
                source_revision=_source_revision(record, member=member, line=line),
                source_origin=source_label,
            )
        )
    return tuple(result)


def _parse_heart_rate(
    records: list[dict[str, Any]], source_label: str
) -> tuple[HeartRateSample, ...]:
    result: list[HeartRateSample] = []
    allowed = {
        "sample_time",
        "utc_offset_seconds",
        "beats_per_minute",
        "source_key",
        "source_revision",
    }
    for line, record in enumerate(records, 1):
        member = "heart-rate.ndjson"
        _reject_unknown_fields(record, allowed=allowed, member=member, line=line)
        sample = _aware_time(record, "sample_time", member=member, line=line)
        offset = _offset(record, "utc_offset_seconds", sample, member=member, line=line)
        bpm = _integer(record, "beats_per_minute", member=member, line=line)
        fallback = f"hr:{sample.astimezone(UTC).isoformat()}:{bpm}"
        result.append(
            HeartRateSample(
                sample_time_utc=sample.astimezone(UTC),
                offset_seconds=offset,
                local_date=sample.date(),
                beats_per_minute=bpm,
                source_key=_optional_source_key(record, fallback, member=member, line=line),
                source_revision=_source_revision(record, member=member, line=line),
                source_origin=source_label,
            )
        )
    return tuple(result)


def _parse_stage(record: dict[str, Any], *, member: str, line: int) -> SleepStage:
    allowed = {
        "start_time",
        "end_time",
        "start_utc_offset_seconds",
        "end_utc_offset_seconds",
        "stage_type",
    }
    _reject_unknown_fields(record, allowed=allowed, member=member, line=line)
    start = _aware_time(record, "start_time", member=member, line=line)
    end = _aware_time(record, "end_time", member=member, line=line)
    if end.astimezone(UTC) <= start.astimezone(UTC):
        raise _error(member, line, "stage end_time must be after start_time")
    stage_type = _required_string(record, "stage_type", member=member, line=line)
    if stage_type not in {"awake", "deep", "light", "rem", "unknown", "asleep", "restless"}:
        raise _error(member, line, "stage_type is not supported")
    return SleepStage(
        start_time_utc=start.astimezone(UTC),
        end_time_utc=end.astimezone(UTC),
        start_offset_seconds=_offset(
            record, "start_utc_offset_seconds", start, member=member, line=line
        ),
        end_offset_seconds=_offset(record, "end_utc_offset_seconds", end, member=member, line=line),
        stage_type=stage_type,
    )


def _parse_sleep(records: list[dict[str, Any]], source_label: str) -> tuple[SleepSession, ...]:
    result: list[SleepSession] = []
    allowed = {
        "start_time",
        "end_time",
        "start_utc_offset_seconds",
        "end_utc_offset_seconds",
        "sleep_type",
        "processed",
        "stages_status",
        "stages",
        "summary",
        "source_key",
        "source_revision",
    }
    for line, record in enumerate(records, 1):
        member = "sleep.ndjson"
        _reject_unknown_fields(record, allowed=allowed, member=member, line=line)
        start = _aware_time(record, "start_time", member=member, line=line)
        end = _aware_time(record, "end_time", member=member, line=line)
        start_utc = start.astimezone(UTC)
        end_utc = end.astimezone(UTC)
        if end_utc <= start_utc:
            raise _error(member, line, "end_time must be after start_time")
        if end_utc - start_utc > MAX_INTERVAL_DURATION:
            raise _error(member, line, "interval exceeds the supported 36-hour duration")
        sleep_type = _required_string(record, "sleep_type", member=member, line=line)
        if sleep_type not in {"classic", "stages"}:
            raise _error(member, line, "sleep_type must be classic or stages")
        processed = record.get("processed")
        if type(processed) is not bool:
            raise _error(member, line, "processed must be a boolean")
        stages_status = _required_string(record, "stages_status", member=member, line=line)
        if stages_status not in {"available", "pending", "unavailable"}:
            raise _error(member, line, "stages_status is not supported")
        if stages_status == "pending" and processed:
            raise _error(member, line, "pending stages must have processed false")
        if stages_status == "available" and not processed:
            raise _error(member, line, "available stages must have processed true")
        stage_records = record.get("stages")
        if stages_status == "available":
            if type(stage_records) is not list:
                raise _error(member, line, "available stages must provide a list")
            stages = tuple(
                _parse_stage(
                    _require_object(item, member=member, line=line), member=member, line=line
                )
                for item in stage_records
            )
        else:
            if "stages" in record:
                raise _error(
                    member, line, "pending or unavailable stages cannot include stage records"
                )
            stages = ()
        for stage in stages:
            if stage.start_time_utc < start_utc or stage.end_time_utc > end_utc:
                raise _error(member, line, "stage interval must fall inside the sleep session")
        fallback = f"sleep:{start_utc.isoformat()}:{end_utc.isoformat()}:{sleep_type}"
        result.append(
            SleepSession(
                start_time_utc=start_utc,
                end_time_utc=end_utc,
                start_offset_seconds=_offset(
                    record, "start_utc_offset_seconds", start, member=member, line=line
                ),
                end_offset_seconds=_offset(
                    record, "end_utc_offset_seconds", end, member=member, line=line
                ),
                end_local_date=end.date(),
                sleep_type=sleep_type,
                processed=processed,
                stages_status=stages_status,
                source_key=_optional_source_key(record, fallback, member=member, line=line),
                source_revision=_source_revision(record, member=member, line=line),
                source_origin=source_label,
                stages=stages,
                summary=_parse_summary(record, member=member, line=line),
            )
        )
    return tuple(result)


def _parse_ndjson(
    archive: zipfile.ZipFile, name: str, limits: ArchiveLimits, total_records: list[int]
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    try:
        info = archive.getinfo(name)
        with archive.open(info, "r") as member:
            line_number = 0
            while True:
                line = member.readline(limits.max_line_bytes + 1)
                if not line:
                    break
                line_number += 1
                if len(line) > limits.max_line_bytes:
                    raise _error(name, line_number, "line exceeds the supported size")
                if not line.strip():
                    raise _error(name, line_number, "empty lines are not supported")
                records.append(
                    _require_object(
                        _json_loads(line, member=name, line=line_number),
                        member=name,
                        line=line_number,
                    )
                )
                total_records[0] += 1
                if total_records[0] > limits.max_records:
                    raise ArchiveFormatError("archive exceeds the supported record limit")
    except _ZIP_MEMBER_READ_ERRORS as error:
        raise ArchiveFormatError(f"{name}: archive member is corrupt or unreadable") from error
    return records


def parse_synthetic_archive(
    data: bytes, *, limits: ArchiveLimits | None = None
) -> NormalizedContribution:
    """Parse only the documented synthetic archive format without extracting it."""

    resolved_limits = limits or ArchiveLimits()
    archive = _validate_zip(data, resolved_limits)
    try:
        names = {info.filename for info in archive.infolist()}
        if "manifest.json" not in names:
            raise ArchiveFormatError("archive must include manifest.json")
        manifest = _require_object(
            _json_loads(
                _read_member(archive, "manifest.json", resolved_limits),
                member="manifest.json",
                line=None,
            ),
            member="manifest.json",
            line=None,
        )
        _reject_unknown_fields(
            manifest,
            allowed={"format", "synthetic", "source", "files"},
            member="manifest.json",
            line=None,
        )
        if manifest.get("format") != ARCHIVE_FORMAT:
            raise ArchiveFormatError(
                "manifest.json: unsupported format; expected fitbit-research-export/v1"
            )
        if manifest.get("synthetic") is not True:
            raise ArchiveFormatError("manifest.json: synthetic must be true for this local fixture")
        source_label = _required_string(manifest, "source", member="manifest.json", line=None)
        if len(source_label) > 240:
            raise _error("manifest.json", None, "source must be at most 240 characters")
        files = _require_object(manifest.get("files"), member="manifest.json", line=None)
        if set(files) != set(_FIXED_FILES):
            raise ArchiveFormatError("manifest.json: files must name steps, heart_rate, and sleep")
        if any(type(value) is not str for value in files.values()):
            raise ArchiveFormatError("manifest.json: file names must be strings")
        for name in files.values():
            _validate_member_name(name)
        if files != _FIXED_FILES:
            raise ArchiveFormatError(
                "manifest.json: files must use the documented fixed member names"
            )
        expected_names = {"manifest.json", *files.values()}
        if names != expected_names:
            raise ArchiveFormatError("archive includes unsupported members")
        total_records = [0]
        steps = _parse_steps(
            _parse_ndjson(archive, files["steps"], resolved_limits, total_records), source_label
        )
        heart_rate = _parse_heart_rate(
            _parse_ndjson(archive, files["heart_rate"], resolved_limits, total_records),
            source_label,
        )
        sleep_sessions = _parse_sleep(
            _parse_ndjson(archive, files["sleep"], resolved_limits, total_records), source_label
        )
        return NormalizedContribution(
            source_label=source_label,
            steps=steps,
            heart_rate=heart_rate,
            sleep_sessions=sleep_sessions,
            metadata={"archive_digest": hashlib.sha256(data).hexdigest()},
        )
    finally:
        archive.close()


def build_sample_archive(*, source: str = "fieldwork-sample", seed: str = "sample") -> bytes:
    """Return a deterministic, uploadable archive using this module's public contract."""

    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    step_count = 500 + int.from_bytes(digest[:2], "big") % 2_000
    manifest = {
        "format": ARCHIVE_FORMAT,
        "synthetic": True,
        "source": source,
        "files": {
            "steps": "steps.ndjson",
            "heart_rate": "heart-rate.ndjson",
            "sleep": "sleep.ndjson",
        },
    }
    records: dict[str, list[dict[str, Any]]] = {
        "steps.ndjson": [
            {
                "start_time": "2026-03-09T09:00:00-07:00",
                "end_time": "2026-03-09T09:30:00-07:00",
                "start_utc_offset_seconds": -25_200,
                "end_utc_offset_seconds": -25_200,
                "count": step_count,
                "source_key": "sample-steps-2026-03-09",
                "source_revision": 1,
            }
        ],
        "heart-rate.ndjson": [
            {
                "sample_time": "2026-03-09T09:05:00-07:00",
                "utc_offset_seconds": -25_200,
                "beats_per_minute": 64 + digest[2] % 24,
                "source_key": "sample-hr-2026-03-09-0905",
                "source_revision": 1,
            },
            {
                "sample_time": "2026-03-09T09:20:00-07:00",
                "utc_offset_seconds": -25_200,
                "beats_per_minute": 64 + digest[3] % 24,
                "source_key": "sample-hr-2026-03-09-0920",
                "source_revision": 1,
            },
        ],
        "sleep.ndjson": [
            {
                "start_time": "2026-03-08T23:00:00-07:00",
                "end_time": "2026-03-09T07:00:00-07:00",
                "start_utc_offset_seconds": -25_200,
                "end_utc_offset_seconds": -25_200,
                "sleep_type": "stages",
                "processed": True,
                "stages_status": "available",
                "source_key": "sample-sleep-2026-03-09",
                "source_revision": 1,
                "stages": [
                    {
                        "start_time": "2026-03-08T23:00:00-07:00",
                        "end_time": "2026-03-09T02:00:00-07:00",
                        "start_utc_offset_seconds": -25_200,
                        "end_utc_offset_seconds": -25_200,
                        "stage_type": "light",
                    },
                    {
                        "start_time": "2026-03-09T03:00:00-07:00",
                        "end_time": "2026-03-09T07:00:00-07:00",
                        "start_utc_offset_seconds": -25_200,
                        "end_utc_offset_seconds": -25_200,
                        "stage_type": "deep",
                    },
                ],
            }
        ],
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        # ZIP defaults stamp each member with local wall time, which makes an
        # otherwise deterministic mock sync produce a new raw digest every two
        # seconds.  Fixed metadata keeps repeated demonstration collection
        # byte-for-byte idempotent.
        def write_member(name: str, payload: str) -> None:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

        write_member("manifest.json", json.dumps(manifest, separators=(",", ":")))
        for name, lines in records.items():
            write_member(name, "\n".join(json.dumps(line, separators=(",", ":")) for line in lines))
    return buffer.getvalue()


def sample_archive_date() -> date:
    """Expose the stable sample date without callers parsing private fixture content."""

    return date(2026, 3, 9)
