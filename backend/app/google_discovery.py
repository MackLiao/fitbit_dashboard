"""Bounded, read-only UTC-date discovery for reconciled Google Health data."""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import httpx

from app.google_probe import (
    _MAPPER_BY_DATA_TYPE,
    _SCOPE_BY_DATA_TYPE,
    GOOGLE_HEALTH_API_BASE_URL,
    GoogleProbeConfigurationError,
    OAuthGrant,
    _positive_timeout,
    _probe_identity,
    _read_bounded_httpx_response,
    _suppress_sensitive_transport_logging,
)
from app.providers import ProviderProtocolError, build_google_health_filter

_DISCOVERY_PAGE_SIZE = 5
_DISCOVERY_MAX_PAGES_PER_STREAM = 5
_DISCOVERY_MAX_RANGE_DAYS = 1_096
_DISCOVERY_MAX_RESPONSE_BYTES = 1 * 1024 * 1024
_DISCOVERY_MAX_PAGE_TOKEN_BYTES = 8 * 1024
_GOOGLE_WEARABLES_SOURCE_FAMILY = "users/me/dataSourceFamilies/google-wearables"
_SOURCE_FAMILY = "google-wearables"
_SOURCE_ORIGIN = "google-health-date-discovery"


@dataclass(frozen=True)
class StreamDateDiscoveryResult:
    """Safe, per-stream discovery metadata with no health values or identifiers."""

    data_type: Literal["steps", "heart-rate", "sleep"]
    access_status: Literal[
        "granted",
        "not_granted",
        "unverified",
        "api_access_denied",
        "authorization_expired",
    ]
    search_status: Literal[
        "not_checked",
        "records_found",
        "no_records_in_range",
        "incomplete",
        "api_unavailable",
    ]
    schema_status: Literal[
        "not_checked",
        "schema_observed_compatible",
        "unsupported_or_incomplete",
    ]
    sampled_record_count: int | None
    found_dates_utc: tuple[date, ...]


@dataclass(frozen=True)
class GoogleHealthDateDiscoveryReport:
    """Serializable result of the isolated bounded date search."""

    range_start_utc: date
    range_end_utc_exclusive: date
    identity_status: Literal[
        "linked",
        "not_attempted",
        "account_not_linked",
        "identity_invalid",
        "api_access_denied",
        "api_unavailable",
        "api_error",
    ]
    streams: tuple[StreamDateDiscoveryResult, ...]
    exit_status: int

    @property
    def sampled_record_count(self) -> int:
        return sum(stream.sampled_record_count or 0 for stream in self.streams)

    @property
    def found_dates_utc(self) -> tuple[date, ...]:
        return tuple(
            sorted({found_day for stream in self.streams for found_day in stream.found_dates_utc})
        )

    def public_dict(self) -> dict[str, object]:
        result = (
            "complete"
            if self.exit_status == 0
            else "partial"
            if self.exit_status == 2
            else "failed"
        )
        return {
            "range_start_utc": self.range_start_utc.isoformat(),
            "range_end_utc_exclusive": self.range_end_utc_exclusive.isoformat(),
            "source_family": _SOURCE_FAMILY,
            "identity_status": self.identity_status,
            "result": result,
            "exit_status": self.exit_status,
            "sampled_record_count": self.sampled_record_count,
            "found_dates_utc": [found_day.isoformat() for found_day in self.found_dates_utc],
            "streams": [
                {
                    "data_type": stream.data_type,
                    "access_status": stream.access_status,
                    "search_status": stream.search_status,
                    "schema_status": stream.schema_status,
                    "sampled_record_count": stream.sampled_record_count,
                    "found_dates_utc": [
                        found_day.isoformat() for found_day in stream.found_dates_utc
                    ],
                }
                for stream in self.streams
            ],
        }


def discover_google_health_dates(
    grant: OAuthGrant,
    start_day: date,
    end_day: date,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout_seconds: float = 15.0,
) -> GoogleHealthDateDiscoveryReport:
    """Find sample dates without retaining or rendering sampled health data.

    ``start_day`` is inclusive and ``end_day`` is exclusive, both interpreted as
    UTC calendar days. The function checks identity before at most five small
    reconciled pages for each granted stream and stops that stream at its first
    nonempty page.
    """

    start, end = _utc_range(start_day, end_day)
    granted = grant.granted_scopes
    if _grant_has_expired(grant):
        streams = _authorization_expired_streams()
        return _report(start_day, end_day, "not_attempted", streams)
    if granted is None:
        streams = _unverified_streams()
        return _report(start_day, end_day, "not_attempted", streams)
    if not any(scope in granted for scope in _SCOPE_BY_DATA_TYPE.values()):
        streams = _not_granted_streams()
        return _report(start_day, end_day, "not_attempted", streams)

    timeout = _positive_timeout(timeout_seconds)
    headers = {"Authorization": f"Bearer {grant.access_token}", "Accept": "application/json"}

    def require_expected_success(response: httpx.Response) -> None:
        # The reused identity helper handles API errors; require exactly 200 for success.
        if response.status_code < 300 and response.status_code != 200:
            raise httpx.ReadError("unexpected Google Health success status")

    with _suppress_sensitive_transport_logging():
        with httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            headers=headers,
            event_hooks={"response": [require_expected_success]},
        ) as client:
            identity_status = _probe_identity(client)
            if identity_status != "linked":
                return _report(
                    start_day,
                    end_day,
                    identity_status,
                    _not_checked_streams(granted),
                )
            streams = tuple(
                _discover_stream(
                    client,
                    data_type,
                    grant=grant,
                    granted=granted,
                    start=start,
                    end=end,
                )
                for data_type in _SCOPE_BY_DATA_TYPE
            )
    return _report(start_day, end_day, "linked", streams)


def _utc_range(start_day: date, end_day: date) -> tuple[datetime, datetime]:
    if type(start_day) is not date or type(end_day) is not date:
        raise GoogleProbeConfigurationError("Google Health discovery range is invalid.")
    start = datetime.combine(start_day, datetime.min.time(), tzinfo=UTC)
    end = datetime.combine(end_day, datetime.min.time(), tzinfo=UTC)
    if end <= start or end - start > timedelta(days=_DISCOVERY_MAX_RANGE_DAYS):
        raise GoogleProbeConfigurationError("Google Health discovery range is invalid.")
    return start, end


def _grant_has_expired(grant: OAuthGrant) -> bool:
    expires_at = grant.expires_at
    if type(expires_at) not in {int, float} or isinstance(expires_at, bool):
        return True
    return not math.isfinite(float(expires_at)) or float(expires_at) <= time.time()


def _authorization_expired_streams() -> tuple[StreamDateDiscoveryResult, ...]:
    return tuple(
        StreamDateDiscoveryResult(
            data_type=data_type,
            access_status="authorization_expired",
            search_status="not_checked",
            schema_status="not_checked",
            sampled_record_count=None,
            found_dates_utc=(),
        )
        for data_type in _SCOPE_BY_DATA_TYPE
    )


def _unverified_streams() -> tuple[StreamDateDiscoveryResult, ...]:
    return tuple(
        StreamDateDiscoveryResult(
            data_type=data_type,
            access_status="unverified",
            search_status="not_checked",
            schema_status="not_checked",
            sampled_record_count=None,
            found_dates_utc=(),
        )
        for data_type in _SCOPE_BY_DATA_TYPE
    )


def _not_granted_streams() -> tuple[StreamDateDiscoveryResult, ...]:
    return tuple(
        StreamDateDiscoveryResult(
            data_type=data_type,
            access_status="not_granted",
            search_status="not_checked",
            schema_status="not_checked",
            sampled_record_count=None,
            found_dates_utc=(),
        )
        for data_type in _SCOPE_BY_DATA_TYPE
    )


def _not_checked_streams(
    granted: frozenset[str],
) -> tuple[StreamDateDiscoveryResult, ...]:
    return tuple(
        StreamDateDiscoveryResult(
            data_type=data_type,
            access_status="granted" if scope in granted else "not_granted",
            search_status="not_checked",
            schema_status="not_checked",
            sampled_record_count=None,
            found_dates_utc=(),
        )
        for data_type, scope in _SCOPE_BY_DATA_TYPE.items()
    )


def _discover_stream(
    client: httpx.Client,
    data_type: Literal["steps", "heart-rate", "sleep"],
    *,
    grant: OAuthGrant,
    granted: frozenset[str],
    start: datetime,
    end: datetime,
) -> StreamDateDiscoveryResult:
    if _SCOPE_BY_DATA_TYPE[data_type] not in granted:
        return StreamDateDiscoveryResult(
            data_type=data_type,
            access_status="not_granted",
            search_status="not_checked",
            schema_status="not_checked",
            sampled_record_count=None,
            found_dates_utc=(),
        )

    page_token: str | None = None
    seen_page_tokens: set[str] = set()
    for page_number in range(_DISCOVERY_MAX_PAGES_PER_STREAM):
        if _grant_has_expired(grant):
            return StreamDateDiscoveryResult(
                data_type=data_type,
                access_status="authorization_expired",
                search_status="incomplete",
                schema_status="not_checked",
                sampled_record_count=None,
                found_dates_utc=(),
            )
        response_result = _request_discovery_page(
            client,
            data_type,
            start=start,
            end=end,
            page_token=page_token,
        )
        if isinstance(response_result, StreamDateDiscoveryResult):
            return response_result
        payload = response_result
        raw_points = payload.get("dataPoints", [])
        if type(raw_points) is not list or len(raw_points) > _DISCOVERY_PAGE_SIZE:
            return _incomplete_result(data_type)
        if raw_points:
            return _sample_nonempty_page(data_type, raw_points, start=start, end=end)

        try:
            page_token = _next_page_token(payload, seen_page_tokens)
        except ProviderProtocolError:
            return _incomplete_result(data_type, sampled_record_count=0)
        if page_token is None:
            return StreamDateDiscoveryResult(
                data_type=data_type,
                access_status="granted",
                search_status="no_records_in_range",
                schema_status="not_checked",
                sampled_record_count=0,
                found_dates_utc=(),
            )
        if page_number + 1 == _DISCOVERY_MAX_PAGES_PER_STREAM:
            return _incomplete_result(data_type, sampled_record_count=0)
    return _incomplete_result(data_type, sampled_record_count=0)


def _request_discovery_page(
    client: httpx.Client,
    data_type: Literal["steps", "heart-rate", "sleep"],
    *,
    start: datetime,
    end: datetime,
    page_token: str | None,
) -> dict[str, Any] | StreamDateDiscoveryResult:
    params: dict[str, str | int] = {
        "filter": build_google_health_filter(data_type, start, end),
        "pageSize": _DISCOVERY_PAGE_SIZE,
        "dataSourceFamily": _GOOGLE_WEARABLES_SOURCE_FAMILY,
    }
    if page_token is not None:
        params["pageToken"] = page_token
    url = f"{GOOGLE_HEALTH_API_BASE_URL}/users/me/dataTypes/{data_type}/dataPoints:reconcile"
    try:
        with client.stream("GET", url, params=params, follow_redirects=False) as response:
            if response.status_code != 200:
                return _non_success_response_result(data_type, response.status_code)
            body = _read_bounded_httpx_response(response, _DISCOVERY_MAX_RESPONSE_BYTES)
    except httpx.HTTPError:
        return StreamDateDiscoveryResult(
            data_type=data_type,
            access_status="granted",
            search_status="api_unavailable",
            schema_status="not_checked",
            sampled_record_count=None,
            found_dates_utc=(),
        )
    try:
        payload = json.loads(body, parse_float=Decimal)
    except (InvalidOperation, RecursionError, ValueError):
        return _incomplete_result(data_type)
    if type(payload) is not dict:
        return _incomplete_result(data_type)
    return payload


def _non_success_response_result(
    data_type: Literal["steps", "heart-rate", "sleep"], status_code: int
) -> StreamDateDiscoveryResult:
    if status_code in {401, 403}:
        return StreamDateDiscoveryResult(
            data_type=data_type,
            access_status="api_access_denied",
            search_status="not_checked",
            schema_status="not_checked",
            sampled_record_count=None,
            found_dates_utc=(),
        )
    if 300 <= status_code < 400 or status_code == 429 or status_code >= 500:
        return StreamDateDiscoveryResult(
            data_type=data_type,
            access_status="granted",
            search_status="api_unavailable",
            schema_status="not_checked",
            sampled_record_count=None,
            found_dates_utc=(),
        )
    return _incomplete_result(data_type)


def _next_page_token(payload: dict[str, Any], seen_page_tokens: set[str]) -> str | None:
    token = payload.get("nextPageToken")
    if token is None or token == "":
        return None
    if type(token) is not str:
        raise ProviderProtocolError("invalid discovery page token")
    try:
        too_large = len(token.encode("utf-8")) > _DISCOVERY_MAX_PAGE_TOKEN_BYTES
    except UnicodeError:
        raise ProviderProtocolError("invalid discovery page token") from None
    if too_large:
        raise ProviderProtocolError("invalid discovery page token")
    if token in seen_page_tokens:
        raise ProviderProtocolError("repeated discovery page token")
    seen_page_tokens.add(token)
    return token


def _sample_nonempty_page(
    data_type: Literal["steps", "heart-rate", "sleep"],
    raw_points: list[Any],
    *,
    start: datetime,
    end: datetime,
) -> StreamDateDiscoveryResult:
    found_days: set[date] = set()
    schema_status: Literal["schema_observed_compatible", "unsupported_or_incomplete"] = (
        "schema_observed_compatible"
    )
    mapper = _MAPPER_BY_DATA_TYPE[data_type]
    for raw_point in raw_points:
        if type(raw_point) is not dict:
            schema_status = "unsupported_or_incomplete"
            continue
        try:
            mapped = mapper(raw_point, source_origin=_SOURCE_ORIGIN)
            instant = _sample_instant(data_type, mapped)
        except (ProviderProtocolError, UnicodeError):
            schema_status = "unsupported_or_incomplete"
            continue
        if not start <= instant < end:
            schema_status = "unsupported_or_incomplete"
            continue
        found_days.add(instant.date())
    return StreamDateDiscoveryResult(
        data_type=data_type,
        access_status="granted",
        search_status="records_found",
        schema_status=schema_status,
        sampled_record_count=len(raw_points),
        found_dates_utc=tuple(sorted(found_days)),
    )


def _sample_instant(data_type: Literal["steps", "heart-rate", "sleep"], mapped: Any) -> datetime:
    if data_type == "steps":
        return mapped.start_time_utc.astimezone(UTC)
    if data_type == "heart-rate":
        return mapped.sample_time_utc.astimezone(UTC)
    return mapped.end_time_utc.astimezone(UTC)


def _incomplete_result(
    data_type: Literal["steps", "heart-rate", "sleep"], *, sampled_record_count: int | None = None
) -> StreamDateDiscoveryResult:
    return StreamDateDiscoveryResult(
        data_type=data_type,
        access_status="granted",
        search_status="incomplete",
        schema_status="not_checked",
        sampled_record_count=sampled_record_count,
        found_dates_utc=(),
    )


def _report(
    start_day: date,
    end_day: date,
    identity_status: Literal[
        "linked",
        "not_attempted",
        "account_not_linked",
        "identity_invalid",
        "api_access_denied",
        "api_unavailable",
        "api_error",
    ],
    streams: tuple[StreamDateDiscoveryResult, ...],
) -> GoogleHealthDateDiscoveryReport:
    return GoogleHealthDateDiscoveryReport(
        range_start_utc=start_day,
        range_end_utc_exclusive=end_day,
        identity_status=identity_status,
        streams=streams,
        exit_status=_exit_status(identity_status, streams),
    )


def _exit_status(identity_status: str, streams: tuple[StreamDateDiscoveryResult, ...]) -> int:
    if identity_status != "linked":
        return 1
    if any(
        stream.access_status in {"api_access_denied", "authorization_expired"}
        or stream.search_status == "api_unavailable"
        for stream in streams
    ):
        return 1
    complete_statuses = {"records_found", "no_records_in_range"}
    all_granted_complete = all(
        stream.access_status == "granted"
        and stream.search_status in complete_statuses
        and stream.schema_status != "unsupported_or_incomplete"
        for stream in streams
    )
    if all_granted_complete and any(stream.search_status == "records_found" for stream in streams):
        return 0
    return 2
