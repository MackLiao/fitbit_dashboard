"""Synthetic provider and explicitly bounded Google Health v4 adapter boundary.

No OAuth token storage or interactive authorization flow exists in this stage.
The live adapter maps controlled responses and fails explicitly until an operator
provides the missing OAuth integration/configuration.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.ingestion import build_sample_archive
from app.normalization import (
    MAX_INTERVAL_DURATION,
    HeartRateSample,
    SleepSession,
    SleepStage,
    StepInterval,
)


class ProviderUnavailableError(RuntimeError):
    """A configured provider cannot run safely in this local build."""


class ProviderProtocolError(ValueError):
    """A controlled provider response does not match the reviewed mapping boundary."""


class ProviderTransientError(RuntimeError):
    """A provider request may be retried by the durable worker."""


_DURATION_SECONDS = re.compile(r"^(-?\d+)s$")
_INT64 = re.compile(r"^\d+$")
_INT64_MAX = (1 << 63) - 1
_PAGE_SIZE_BY_TYPE = {"steps": 10_000, "heart-rate": 10_000, "sleep": 25}


def build_mock_archive(connection_id: uuid.UUID) -> bytes:
    """Return a deterministic synthetic archive consumed by the normal archive parser."""

    return build_sample_archive(source="fieldwork-mock", seed=str(connection_id))


@dataclass(frozen=True)
class GoogleHealthV4Adapter:
    """HTTP mapping boundary; callers must provide real OAuth transport separately."""

    enabled: bool = False
    base_url: str = "https://health.googleapis.com/v4"
    max_pages: int = 100

    def require_available(self) -> None:
        if not self.enabled:
            raise ProviderUnavailableError(
                "Google Health v4 is unavailable because OAuth configuration is not configured."
            )

    def list_data_points(
        self,
        client: httpx.Client,
        data_type: str,
        *,
        filter_expression: str,
    ) -> list[dict[str, Any]]:
        """Fetch bounded pages without a mock fallback or unbounded continuation loop."""

        self.require_available()
        if data_type not in _PAGE_SIZE_BY_TYPE:
            raise ProviderProtocolError("unsupported Google Health data type")
        if self.max_pages < 1:
            raise ProviderProtocolError("Google Health page limit must be positive")
        page_token: str | None = None
        points: list[dict[str, Any]] = []
        for page_number in range(self.max_pages):
            params: dict[str, str | int] = {
                "filter": filter_expression,
                "pageSize": _PAGE_SIZE_BY_TYPE[data_type],
            }
            if page_token is not None:
                params["pageToken"] = page_token
            url = f"{self.base_url.rstrip('/')}/users/me/dataTypes/{quote(data_type)}/dataPoints"
            try:
                response = client.get(url, params=params)
            except httpx.RequestError as error:
                raise ProviderTransientError(
                    "Google Health request could not be completed"
                ) from error
            if response.status_code >= 500 or response.status_code == 429:
                raise ProviderTransientError("Google Health returned a transient service error")
            if response.status_code >= 400:
                raise ProviderProtocolError("Google Health rejected the data-point request")
            try:
                payload = response.json()
            except ValueError as error:
                raise ProviderProtocolError("Google Health returned invalid JSON") from error
            if type(payload) is not dict or type(payload.get("dataPoints", [])) is not list:
                raise ProviderProtocolError("Google Health response has invalid dataPoints")
            for point in payload.get("dataPoints", []):
                if type(point) is not dict:
                    raise ProviderProtocolError("Google Health dataPoints must be objects")
                points.append(point)
            page_token = payload.get("nextPageToken")
            if page_token is None:
                return points
            if type(page_token) is not str or not page_token:
                raise ProviderProtocolError("Google Health nextPageToken is invalid")
            if page_number + 1 == self.max_pages:
                raise ProviderProtocolError("Google Health page limit was reached")
        raise ProviderProtocolError("Google Health page limit was reached")


def map_google_steps(data_point: dict[str, Any], *, source_origin: str) -> StepInterval:
    steps = _object(data_point.get("steps"), "steps")
    interval = _object(steps.get("interval"), "steps.interval")
    start = _time(interval.get("startTime"), "steps.interval.startTime")
    end = _time(interval.get("endTime"), "steps.interval.endTime")
    if end.astimezone(UTC) <= start.astimezone(UTC):
        raise ProviderProtocolError("Google Health steps interval is not positive")
    if end.astimezone(UTC) - start.astimezone(UTC) > MAX_INTERVAL_DURATION:
        raise ProviderProtocolError(
            "Google Health steps interval exceeds the supported 36-hour duration"
        )
    count = _int64(steps.get("count"), "steps.count")
    return StepInterval(
        start_time_utc=start.astimezone(UTC),
        end_time_utc=end.astimezone(UTC),
        start_offset_seconds=_offset(interval.get("startUtcOffset"), start, "steps.startUtcOffset"),
        end_offset_seconds=_offset(interval.get("endUtcOffset"), end, "steps.endUtcOffset"),
        local_date=start.date(),
        count=count,
        source_key=_source_key(
            data_point,
            "steps",
            {"start": start.isoformat(), "end": end.isoformat(), "count": count},
        ),
        source_revision=_source_revision(data_point),
        source_origin=source_origin,
    )


def map_google_heart_rate(data_point: dict[str, Any], *, source_origin: str) -> HeartRateSample:
    heart_rate = _object(data_point.get("heartRate"), "heartRate")
    sample_time = _object(heart_rate.get("sampleTime"), "heartRate.sampleTime")
    sample = _time(sample_time.get("physicalTime"), "heartRate.sampleTime.physicalTime")
    bpm = _int64(heart_rate.get("beatsPerMinute"), "heartRate.beatsPerMinute")
    return HeartRateSample(
        sample_time_utc=sample.astimezone(UTC),
        offset_seconds=_offset(heart_rate.get("utcOffset"), sample, "heartRate.utcOffset"),
        local_date=sample.date(),
        beats_per_minute=bpm,
        source_key=_source_key(data_point, "heart-rate", {"time": sample.isoformat(), "bpm": bpm}),
        source_revision=_source_revision(data_point),
        source_origin=source_origin,
    )


def map_google_sleep(data_point: dict[str, Any], *, source_origin: str) -> SleepSession:
    sleep = _object(data_point.get("sleep"), "sleep")
    interval = _object(sleep.get("interval"), "sleep.interval")
    start = _time(interval.get("startTime"), "sleep.interval.startTime")
    end = _time(interval.get("endTime"), "sleep.interval.endTime")
    if end.astimezone(UTC) <= start.astimezone(UTC):
        raise ProviderProtocolError("Google Health sleep interval is not positive")
    if end.astimezone(UTC) - start.astimezone(UTC) > MAX_INTERVAL_DURATION:
        raise ProviderProtocolError(
            "Google Health sleep interval exceeds the supported 36-hour duration"
        )
    metadata = sleep.get("metadata", {})
    if type(metadata) is not dict:
        raise ProviderProtocolError("sleep.metadata must be an object")
    processed = metadata.get("processed", False)
    if type(processed) is not bool:
        raise ProviderProtocolError("sleep.metadata.processed must be a boolean")
    stages_status = _sleep_stages_status(metadata.get("stagesStatus"), processed)
    raw_stages = sleep.get("stages", [])
    if type(raw_stages) is not list:
        raise ProviderProtocolError("sleep.stages must be a list")
    if stages_status != "available" and raw_stages:
        raise ProviderProtocolError("pending or unavailable sleep stages must not contain records")
    stages = tuple(_map_google_stage(stage, start, end) for stage in raw_stages)
    sleep_type = sleep.get("type")
    if type(sleep_type) is not str or sleep_type.upper() not in {"CLASSIC", "STAGES"}:
        raise ProviderProtocolError("sleep.type must be CLASSIC or STAGES")
    summary = _google_sleep_summary(sleep)
    return SleepSession(
        start_time_utc=start.astimezone(UTC),
        end_time_utc=end.astimezone(UTC),
        start_offset_seconds=_offset(interval.get("startUtcOffset"), start, "sleep.startUtcOffset"),
        end_offset_seconds=_offset(interval.get("endUtcOffset"), end, "sleep.endUtcOffset"),
        end_local_date=end.date(),
        sleep_type=sleep_type.lower(),
        processed=processed,
        stages_status=stages_status,
        source_key=_source_key(
            data_point,
            "sleep",
            {"start": start.isoformat(), "end": end.isoformat(), "type": sleep_type.upper()},
        ),
        source_revision=_source_revision(data_point),
        source_origin=source_origin,
        stages=stages,
        summary=summary,
    )


def _map_google_stage(raw: Any, session_start: datetime, session_end: datetime) -> SleepStage:
    stage = _object(raw, "sleep.stage")
    start = _time(stage.get("startTime"), "sleep.stage.startTime")
    end = _time(stage.get("endTime"), "sleep.stage.endTime")
    if end.astimezone(UTC) <= start.astimezone(UTC):
        raise ProviderProtocolError("sleep stage interval is not positive")
    if start.astimezone(UTC) < session_start.astimezone(UTC) or end.astimezone(
        UTC
    ) > session_end.astimezone(UTC):
        raise ProviderProtocolError("sleep stage is outside its session")
    stage_type = stage.get("type")
    if type(stage_type) is not str:
        raise ProviderProtocolError("sleep.stage.type must be a string")
    normalized_type = stage_type.lower()
    if normalized_type not in {"awake", "deep", "light", "rem", "unknown"}:
        normalized_type = "unknown"
    return SleepStage(
        start_time_utc=start.astimezone(UTC),
        end_time_utc=end.astimezone(UTC),
        start_offset_seconds=_offset(
            stage.get("startUtcOffset"), start, "sleep.stage.startUtcOffset"
        ),
        end_offset_seconds=_offset(stage.get("endUtcOffset"), end, "sleep.stage.endUtcOffset"),
        stage_type=normalized_type,
    )


def _google_sleep_summary(sleep: dict[str, Any]) -> dict[str, int] | None:
    raw_summary = sleep.get("summary")
    if raw_summary is None:
        return None
    summary_object = _object(raw_summary, "sleep.summary")
    if "minutesAsleep" not in summary_object:
        return None
    return {
        "asleep_minutes": _int64(summary_object["minutesAsleep"], "sleep.summary.minutesAsleep")
    }


def _sleep_stages_status(value: Any, processed: bool) -> str:
    if value is None:
        return "unavailable" if processed else "pending"
    if type(value) is not str:
        raise ProviderProtocolError("sleep.metadata.stagesStatus must be a string")
    normalized = value.upper().removeprefix("STAGES_STATUS_")
    mapping = {"AVAILABLE": "available", "PENDING": "pending", "UNAVAILABLE": "unavailable"}
    if normalized not in mapping:
        raise ProviderProtocolError("sleep.metadata.stagesStatus is unsupported")
    status = mapping[normalized]
    if status == "available" and not processed:
        raise ProviderProtocolError("available sleep stages require processed true")
    if status == "pending" and processed:
        raise ProviderProtocolError("pending sleep stages require processed false")
    return status


def _source_key(data_point: dict[str, Any], measure: str, fallback: dict[str, Any]) -> str:
    name = data_point.get("name")
    if type(name) is str and name:
        return f"private-name:{hashlib.sha256(name.encode('utf-8')).hexdigest()}"
    digest = hashlib.sha256(json.dumps(fallback, sort_keys=True).encode("utf-8")).hexdigest()
    return f"derived:{measure}:{digest}"


def _source_revision(data_point: dict[str, Any]) -> int:
    for field in ("updateTime", "createTime"):
        value = data_point.get(field)
        if value is None:
            continue
        parsed = _time(value, field)
        revision = int(parsed.timestamp() * 1_000_000)
        if not 0 <= revision <= _INT64_MAX:
            raise ProviderProtocolError(f"{field} is outside supported source revision bounds")
        return revision
    return 0


def _object(value: Any, field: str) -> dict[str, Any]:
    if type(value) is not dict:
        raise ProviderProtocolError(f"{field} must be an object")
    return value


def _time(value: Any, field: str) -> datetime:
    if type(value) is not str:
        raise ProviderProtocolError(f"{field} must be an RFC3339 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ProviderProtocolError(f"{field} must be an RFC3339 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ProviderProtocolError(f"{field} must include an offset")
    return parsed


def _int64(value: Any, field: str) -> int:
    if type(value) is not str or not _INT64.fullmatch(value):
        raise ProviderProtocolError(f"{field} must be a non-negative integer string")
    parsed = int(value)
    if parsed > _INT64_MAX:
        raise ProviderProtocolError(f"{field} exceeds signed 64-bit storage")
    return parsed


def _offset(value: Any, instant: datetime, field: str) -> int:
    if type(value) is not str:
        raise ProviderProtocolError(f"{field} must be a duration string")
    match = _DURATION_SECONDS.fullmatch(value)
    if match is None:
        raise ProviderProtocolError(f"{field} must be a whole-second duration")
    seconds = int(match.group(1))
    if not -64_800 <= seconds <= 64_800:
        raise ProviderProtocolError(f"{field} is outside supported offset bounds")
    actual_offset = instant.utcoffset()
    actual = int(actual_offset.total_seconds()) if actual_offset is not None else None
    if actual != seconds:
        raise ProviderProtocolError(f"{field} does not match its timestamp offset")
    return seconds
