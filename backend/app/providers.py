"""Synthetic provider and explicitly bounded Google Health v4 adapter boundary.

The application has no OAuth token storage or interactive authorization flow.
The separate ``app.google_probe`` operator diagnostic supplies an in-memory,
one-day read-only transport while the application integration remains disabled.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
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


_DURATION_SECONDS = re.compile(r"^(-?\d+)(?:\.(\d{1,9}))?s$")
_INT64 = re.compile(r"^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1
_MAX_LOSSLESS_FLOAT_INTEGER = 1 << 53
_PAGE_SIZE_BY_TYPE = {"steps": 10_000, "heart-rate": 10_000, "sleep": 25}
_MAX_PAGE_RESPONSE_BYTES = 8 * 1024 * 1024
_MAX_TOTAL_POINTS = 100_000
_RESPONSE_READ_CHUNK_BYTES = 64 * 1024
_GOOGLE_WEARABLES_SOURCE_FAMILY = "users/me/dataSourceFamilies/google-wearables"
_PHYSICAL_TIME_FILTER_FIELD_BY_TYPE = {
    "steps": "steps.interval.start_time",
    "heart-rate": "heart_rate.sample_time.physical_time",
    "sleep": "sleep.interval.end_time",
}


def build_mock_archive(connection_id: uuid.UUID) -> bytes:
    """Return a deterministic synthetic archive consumed by the normal archive parser."""

    return build_sample_archive(source="fieldwork-mock", seed=str(connection_id))


def build_google_health_filter(data_type: str, start: datetime, end: datetime) -> str:
    """Build the documented physical-time half-open filter for a supported stream."""

    field = _PHYSICAL_TIME_FILTER_FIELD_BY_TYPE.get(data_type)
    if field is None:
        raise ProviderProtocolError("unsupported Google Health data type")
    start_utc = _filter_time(start, "filter start")
    end_utc = _filter_time(end, "filter end")
    if end_utc <= start_utc:
        raise ProviderProtocolError("Google Health filter range must be positive")
    start_literal = _format_filter_time(start_utc)
    end_literal = _format_filter_time(end_utc)
    return f'{field} >= "{start_literal}" AND {field} < "{end_literal}"'


@dataclass(frozen=True)
class GoogleHealthV4Adapter:
    """HTTP mapping boundary; callers must provide real OAuth transport separately."""

    enabled: bool = False
    base_url: str = "https://health.googleapis.com/v4"
    max_pages: int = 100
    max_page_response_bytes: int = _MAX_PAGE_RESPONSE_BYTES
    max_total_points: int = _MAX_TOTAL_POINTS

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

        return self._fetch_data_points(
            client,
            data_type,
            filter_expression=filter_expression,
            reconciled=False,
        )

    def reconcile_data_points(
        self,
        client: httpx.Client,
        data_type: str,
        *,
        filter_expression: str,
    ) -> list[dict[str, Any]]:
        """Fetch Google/ Fitbit wearable data through the reconciled endpoint."""

        return self._fetch_data_points(
            client,
            data_type,
            filter_expression=filter_expression,
            reconciled=True,
        )

    def _fetch_data_points(
        self,
        client: httpx.Client,
        data_type: str,
        *,
        filter_expression: str,
        reconciled: bool,
    ) -> list[dict[str, Any]]:
        """Fetch a bounded page sequence from one reviewed collection endpoint."""

        self.require_available()
        if data_type not in _PAGE_SIZE_BY_TYPE:
            raise ProviderProtocolError("unsupported Google Health data type")
        self._validate_page_limits()
        endpoint = "dataPoints:reconcile" if reconciled else "dataPoints"
        url = f"{self.base_url.rstrip('/')}/users/me/dataTypes/{quote(data_type)}/{endpoint}"
        page_token: str | None = None
        seen_page_tokens: set[str] = set()
        points: list[dict[str, Any]] = []
        for page_number in range(self.max_pages):
            params: dict[str, str | int] = {
                "filter": filter_expression,
                "pageSize": _PAGE_SIZE_BY_TYPE[data_type],
            }
            if page_token is not None:
                params["pageToken"] = page_token
            if reconciled:
                params["dataSourceFamily"] = _GOOGLE_WEARABLES_SOURCE_FAMILY
            try:
                with client.stream("GET", url, params=params, follow_redirects=False) as response:
                    self._raise_for_response_status(response)
                    body = self._read_bounded_response(response)
            except httpx.HTTPError:
                raise ProviderTransientError(
                    "Google Health request could not be completed"
                ) from None
            try:
                payload = json.loads(body, parse_float=Decimal)
            except (InvalidOperation, RecursionError, ValueError):
                raise ProviderProtocolError("Google Health returned invalid JSON") from None
            raw_points = payload.get("dataPoints", []) if type(payload) is dict else None
            if type(raw_points) is not list:
                raise ProviderProtocolError("Google Health response has invalid dataPoints")
            if len(points) + len(raw_points) > self.max_total_points:
                raise ProviderProtocolError("Google Health data-point limit was reached")
            for point in raw_points:
                if type(point) is not dict:
                    raise ProviderProtocolError("Google Health dataPoints must be objects")
                points.append(point)
            next_page_token = payload.get("nextPageToken")
            if next_page_token is None or next_page_token == "":
                return points
            if type(next_page_token) is not str:
                raise ProviderProtocolError("Google Health nextPageToken is invalid")
            if next_page_token in seen_page_tokens:
                raise ProviderProtocolError("Google Health returned a repeated page token")
            seen_page_tokens.add(next_page_token)
            if page_number + 1 == self.max_pages:
                raise ProviderProtocolError("Google Health page limit was reached")
            page_token = next_page_token
        raise ProviderProtocolError("Google Health page limit was reached")

    def _validate_page_limits(self) -> None:
        for value, label in (
            (self.max_pages, "page"),
            (self.max_page_response_bytes, "page response byte"),
            (self.max_total_points, "data-point"),
        ):
            if type(value) is not int or value < 1:
                raise ProviderProtocolError(f"Google Health {label} limit must be positive")

    def _raise_for_response_status(self, response: httpx.Response) -> None:
        if 300 <= response.status_code < 400:
            raise ProviderProtocolError("Google Health redirects are not allowed")
        if response.status_code >= 500 or response.status_code == 429:
            raise ProviderTransientError("Google Health returned a transient service error")
        if response.status_code >= 400:
            raise ProviderProtocolError("Google Health rejected the data-point request")

    def _read_bounded_response(self, response: httpx.Response) -> bytes:
        body = bytearray()
        chunk_size = min(_RESPONSE_READ_CHUNK_BYTES, self.max_page_response_bytes)
        for chunk in response.iter_bytes(chunk_size=chunk_size):
            if len(body) + len(chunk) > self.max_page_response_bytes:
                raise ProviderProtocolError("Google Health response exceeded the page byte limit")
            body.extend(chunk)
        return bytes(body)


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
    # A present, valid steps interval with no count is Google's list/reconcile
    # representation of an observed true zero. A null or malformed count still fails.
    count = (
        0
        if "count" not in steps
        else _bounded_int64(steps["count"], "steps.count", minimum=0, maximum=1_000_000)
    )
    start_utc = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    start_offset = _observed_offset(interval.get("startUtcOffset"), "steps.startUtcOffset")
    end_offset = _observed_offset(interval.get("endUtcOffset"), "steps.endUtcOffset")
    return StepInterval(
        start_time_utc=start_utc,
        end_time_utc=end_utc,
        start_offset_seconds=start_offset,
        end_offset_seconds=end_offset,
        local_date=_local_date(start_utc, start_offset),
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
    # This is the raw heart-rate stream. Aggregate values from other data types
    # are intentionally not used as substitutes for individual samples.
    bpm = _bounded_int64(
        heart_rate.get("beatsPerMinute"),
        "heartRate.beatsPerMinute",
        minimum=1,
        maximum=300,
    )
    sample_utc = sample.astimezone(UTC)
    offset = _observed_offset(sample_time.get("utcOffset"), "heartRate.sampleTime.utcOffset")
    return HeartRateSample(
        sample_time_utc=sample_utc,
        offset_seconds=offset,
        local_date=_local_date(sample_utc, offset),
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
    sleep_type = sleep.get("type")
    if type(sleep_type) is not str or sleep_type.upper() not in {"CLASSIC", "STAGES"}:
        raise ProviderProtocolError("sleep.type must be CLASSIC or STAGES")
    normalized_sleep_type = sleep_type.lower()
    metadata = sleep.get("metadata", {})
    if type(metadata) is not dict:
        raise ProviderProtocolError("sleep.metadata must be an object")
    processed = metadata.get("processed", False)
    if type(processed) is not bool:
        raise ProviderProtocolError("sleep.metadata.processed must be a boolean")
    raw_stages = sleep.get("stages", [])
    if type(raw_stages) is not list:
        raise ProviderProtocolError("sleep.stages must be a list")
    stages_status = _sleep_stages_status(
        metadata.get("stagesStatus"),
        processed,
        sleep_type=normalized_sleep_type,
        has_segments=bool(raw_stages),
    )
    if stages_status != "available" and raw_stages:
        raise ProviderProtocolError("pending or unavailable sleep stages must not contain records")
    stages = tuple(_map_google_stage(stage, start, end) for stage in raw_stages)
    summary = _google_sleep_summary(sleep)
    start_utc = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    start_offset = _observed_offset(interval.get("startUtcOffset"), "sleep.startUtcOffset")
    end_offset = _observed_offset(interval.get("endUtcOffset"), "sleep.endUtcOffset")
    return SleepSession(
        start_time_utc=start_utc,
        end_time_utc=end_utc,
        start_offset_seconds=start_offset,
        end_offset_seconds=end_offset,
        end_local_date=_local_date(end_utc, end_offset),
        sleep_type=normalized_sleep_type,
        processed=processed,
        stages_status=stages_status,
        source_key=_source_key(
            data_point,
            "sleep",
            {"start": start.isoformat(), "end": end.isoformat(), "type": sleep_type.upper()},
        ),
        source_revision=_source_revision(sleep),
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
    # CLASSIC carries ASLEEP/RESTLESS, whereas STAGES carries LIGHT/REM/DEEP.
    # Keep both reviewed representations intact; any other provider value remains
    # explicitly unknown instead of being treated as a fabricated zero-duration state.
    if normalized_type not in {
        "awake",
        "asleep",
        "restless",
        "deep",
        "light",
        "rem",
        "unknown",
    }:
        normalized_type = "unknown"
    return SleepStage(
        start_time_utc=start.astimezone(UTC),
        end_time_utc=end.astimezone(UTC),
        start_offset_seconds=_observed_offset(
            stage.get("startUtcOffset"), "sleep.stage.startUtcOffset"
        ),
        end_offset_seconds=_observed_offset(stage.get("endUtcOffset"), "sleep.stage.endUtcOffset"),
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
        "asleep_minutes": _bounded_int64(
            summary_object["minutesAsleep"],
            "sleep.summary.minutesAsleep",
            minimum=0,
            maximum=_INT64_MAX,
        )
    }


def _sleep_stages_status(
    value: Any,
    processed: bool,
    *,
    sleep_type: str,
    has_segments: bool,
) -> str:
    """Map Google's processing outcome to the app's availability contract.

    ``metadata.stagesStatus`` reports the STAGES algorithm outcome.  It cannot
    invalidate usable CLASSIC ASLEEP/RESTLESS segments, which are a separate
    representation and remain available when present on a processed session.
    """

    statuses = {
        "STAGES_STATE_UNSPECIFIED",
        "REJECTED_COVERAGE",
        "REJECTED_MAX_GAP",
        "REJECTED_START_GAP",
        "REJECTED_END_GAP",
        "REJECTED_NAP",
        "REJECTED_SERVER",
        "TIMEOUT",
        "SUCCEEDED",
        "PROCESSING_INTERNAL_ERROR",
    }
    if value is None:
        normalized = "STAGES_STATE_UNSPECIFIED"
    elif type(value) is str:
        normalized = value.upper()
    else:
        raise ProviderProtocolError("sleep.metadata.stagesStatus must be a string")
    if normalized not in statuses:
        raise ProviderProtocolError("sleep.metadata.stagesStatus is unsupported")
    if not processed:
        return "pending"
    if sleep_type == "classic" and has_segments:
        return "available"
    return "available" if normalized == "SUCCEEDED" else "unavailable"


def _source_key(data_point: dict[str, Any], measure: str, fallback: dict[str, Any]) -> str:
    for field in ("dataPointName", "name"):
        name = data_point.get(field)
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
    except ValueError:
        raise ProviderProtocolError(f"{field} must be an RFC3339 timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ProviderProtocolError(f"{field} must include an offset")
    return parsed


def _filter_time(value: Any, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ProviderProtocolError(f"{field} must be an aware datetime")
    return value.astimezone(UTC)


def _format_filter_time(value: datetime) -> str:
    timespec = "microseconds" if value.microsecond else "seconds"
    return value.astimezone(UTC).isoformat(timespec=timespec).replace("+00:00", "Z")


def _int64(value: Any, field: str) -> int:
    if type(value) is bool:
        raise ProviderProtocolError(f"{field} must be an integer")
    if type(value) is int:
        parsed = value
    elif type(value) is float:
        if (
            not math.isfinite(value)
            or not value.is_integer()
            or abs(value) > _MAX_LOSSLESS_FLOAT_INTEGER
        ):
            raise ProviderProtocolError(f"{field} must be a lossless integer")
        parsed = int(value)
    elif type(value) is Decimal:
        if not value.is_finite() or value != value.to_integral_value():
            raise ProviderProtocolError(f"{field} must be an integer")
        if value < _INT64_MIN or value > _INT64_MAX:
            raise ProviderProtocolError(f"{field} exceeds signed 64-bit storage")
        parsed = int(value)
    elif type(value) is str and _INT64.fullmatch(value):
        try:
            decimal_value = Decimal(value)
        except InvalidOperation:
            raise ProviderProtocolError(f"{field} must be an integer") from None
        if not decimal_value.is_finite() or decimal_value != decimal_value.to_integral_value():
            raise ProviderProtocolError(f"{field} must be an integer")
        if decimal_value < _INT64_MIN or decimal_value > _INT64_MAX:
            raise ProviderProtocolError(f"{field} exceeds signed 64-bit storage")
        parsed = int(decimal_value)
    else:
        raise ProviderProtocolError(f"{field} must be an integer")
    if not _INT64_MIN <= parsed <= _INT64_MAX:
        raise ProviderProtocolError(f"{field} exceeds signed 64-bit storage")
    return parsed


def _bounded_int64(value: Any, field: str, *, minimum: int, maximum: int) -> int:
    parsed = _int64(value, field)
    if not minimum <= parsed <= maximum:
        raise ProviderProtocolError(f"{field} is outside supported bounds")
    return parsed


def _observed_offset(value: Any, field: str) -> int:
    """Validate the independent observed civil offset supplied by Google.

    The REST API serializes Timestamp fields in UTC (``Z``), so comparing this
    duration to the textual timestamp offset would reject valid responses.
    """

    if type(value) is not str:
        raise ProviderProtocolError(f"{field} must be a duration string")
    match = _DURATION_SECONDS.fullmatch(value)
    if match is None or (match.group(2) is not None and match.group(2).strip("0")):
        raise ProviderProtocolError(f"{field} must be a whole-second duration")
    seconds = int(match.group(1))
    if not -64_800 <= seconds <= 64_800:
        raise ProviderProtocolError(f"{field} is outside supported offset bounds")
    return seconds


def _local_date(instant: datetime, offset_seconds: int) -> date:
    return (instant.astimezone(UTC) + timedelta(seconds=offset_seconds)).date()
