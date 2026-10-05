from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import date

import httpx
import pytest

from app.google_discovery import discover_google_health_dates
from app.google_probe import GOOGLE_HEALTH_SCOPES, GoogleProbeConfigurationError, OAuthGrant

ACCESS_TOKEN = "discovery-access-token-sentinel"
HEALTH_USER_ID = "private-health-user-sentinel"
PAGE_TOKEN = "private-page-token-sentinel"


def _grant() -> OAuthGrant:
    return OAuthGrant(
        access_token=ACCESS_TOKEN,
        expires_at=time.time() + 3600,
        granted_scopes=frozenset(GOOGLE_HEALTH_SCOPES),
    )


def _steps_point() -> dict[str, object]:
    return {
        "dataPointName": "private-step-id",
        "steps": {
            "interval": {
                "startTime": "2026-10-01T01:00:00Z",
                "endTime": "2026-10-01T02:00:00Z",
                "startUtcOffset": "0s",
                "endUtcOffset": "0s",
            },
            "count": "1",
        },
    }


def _heart_rate_point() -> dict[str, object]:
    return {
        "dataPointName": "private-heart-rate-id",
        "heartRate": {
            "sampleTime": {"physicalTime": "2026-10-01T03:00:00Z", "utcOffset": "0s"},
            "beatsPerMinute": "72",
        },
    }


def _sleep_point() -> dict[str, object]:
    return {
        "dataPointName": "private-sleep-id",
        "sleep": {
            "interval": {
                "startTime": "2026-10-01T04:00:00Z",
                "endTime": "2026-10-01T10:00:00Z",
                "startUtcOffset": "0s",
                "endUtcOffset": "0s",
            },
            "type": "CLASSIC",
            "metadata": {"processed": True, "stagesStatus": "SUCCEEDED"},
        },
    }


def test_discovery_samples_first_nonempty_page_and_only_emits_safe_metadata() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["authorization"] == f"Bearer {ACCESS_TOKEN}"
        if request.url.path == "/v4/users/me/identity":
            return httpx.Response(200, json={"healthUserId": HEALTH_USER_ID})
        if request.url.path.endswith("/dataTypes/steps/dataPoints:reconcile"):
            return httpx.Response(
                200,
                json={"dataPoints": [_steps_point()], "nextPageToken": PAGE_TOKEN},
            )
        if request.url.path.endswith("/dataTypes/heart-rate/dataPoints:reconcile"):
            return httpx.Response(200, json={"dataPoints": [_heart_rate_point()]})
        if request.url.path.endswith("/dataTypes/sleep/dataPoints:reconcile"):
            return httpx.Response(200, json={"dataPoints": [_sleep_point()]})
        return httpx.Response(404)

    report = discover_google_health_dates(
        _grant(),
        date(2026, 10, 1),
        date(2026, 10, 2),
        transport=httpx.MockTransport(handler),
    )

    assert report.exit_status == 0
    assert report.public_dict() == {
        "range_start_utc": "2026-10-01",
        "range_end_utc_exclusive": "2026-10-02",
        "source_family": "google-wearables",
        "identity_status": "linked",
        "result": "complete",
        "exit_status": 0,
        "sampled_record_count": 3,
        "found_dates_utc": ["2026-10-01"],
        "streams": [
            {
                "data_type": "steps",
                "access_status": "granted",
                "search_status": "records_found",
                "schema_status": "schema_observed_compatible",
                "sampled_record_count": 1,
                "found_dates_utc": ["2026-10-01"],
            },
            {
                "data_type": "heart-rate",
                "access_status": "granted",
                "search_status": "records_found",
                "schema_status": "schema_observed_compatible",
                "sampled_record_count": 1,
                "found_dates_utc": ["2026-10-01"],
            },
            {
                "data_type": "sleep",
                "access_status": "granted",
                "search_status": "records_found",
                "schema_status": "schema_observed_compatible",
                "sampled_record_count": 1,
                "found_dates_utc": ["2026-10-01"],
            },
        ],
    }
    stream_requests = requests[1:]
    assert len(stream_requests) == 3
    assert all(request.url.params["pageSize"] == "5" for request in stream_requests)
    assert all(
        request.url.params["dataSourceFamily"] == "users/me/dataSourceFamilies/google-wearables"
        for request in stream_requests
    )
    assert all("pageToken" not in request.url.params for request in stream_requests)

    rendered = json.dumps(report.public_dict(), sort_keys=True)
    for private_value in (
        ACCESS_TOKEN,
        HEALTH_USER_ID,
        PAGE_TOKEN,
        "private-step-id",
        "private-heart-rate-id",
        "private-sleep-id",
        "beatsPerMinute",
    ):
        assert private_value not in rendered


def _run_pages(pages, *, grant=None, identity_status=200, identity=None):
    requests = []
    page_iterator = iter(pages)

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/identity"):
            return httpx.Response(
                identity_status, json=identity or {"healthUserId": HEALTH_USER_ID}
            )
        page = next(page_iterator)
        if isinstance(page, httpx.Response):
            return page
        return httpx.Response(200, json=page)

    report = discover_google_health_dates(
        grant or replace(_grant(), granted_scopes=frozenset(GOOGLE_HEALTH_SCOPES[:1])),
        date(2026, 10, 1),
        date(2026, 10, 2),
        transport=httpx.MockTransport(handler),
    )
    return report, requests


def test_complete_empty_is_not_populated_schema():
    report, requests = _run_pages([{}, {}, {}], grant=_grant())
    assert len(requests) == 4
    assert report.exit_status == 2
    assert all(s.search_status == "no_records_in_range" for s in report.streams)
    assert all(s.schema_status == "not_checked" for s in report.streams)


def test_empty_intermediate_page_is_followed_until_sample_found():
    report, requests = _run_pages(
        [
            {"nextPageToken": PAGE_TOKEN},
            {"dataPoints": [_steps_point()]},
        ]
    )
    assert len(requests) == 3
    assert requests[-1].url.params["pageToken"] == PAGE_TOKEN
    assert report.streams[0].search_status == "records_found"
    assert report.streams[0].schema_status == "schema_observed_compatible"
    assert report.exit_status == 2  # Other scopes were not granted.


@pytest.mark.parametrize("token", [42, [], {}, "x" * 8193, "\ud800"])
def test_invalid_page_token_is_incomplete_not_empty(token):
    # Escaped surrogate also checks controlled handling of malformed Unicode.
    page = httpx.Response(200, content=json.dumps({"nextPageToken": token}).encode())
    report, requests = _run_pages([page])
    assert len(requests) == 2
    assert report.streams[0].search_status == "incomplete"


def test_repeated_token_and_page_ceiling_are_incomplete():
    repeated, requests = _run_pages([{"nextPageToken": PAGE_TOKEN}] * 2)
    assert len(requests) == 3
    assert repeated.streams[0].search_status == "incomplete"
    limited, requests = _run_pages([{"nextPageToken": str(i)} for i in range(5)])
    assert len(requests) == 6
    assert limited.streams[0].search_status == "incomplete"


@pytest.mark.parametrize(
    "payload", [[], {"dataPoints": None}, {"dataPoints": {}}, {"dataPoints": [{}] * 6}]
)
def test_invalid_page_is_incomplete(payload):
    report, _ = _run_pages([payload])
    assert report.streams[0].search_status == "incomplete"


@pytest.mark.parametrize("point", [None, {}, {"steps": {}}, _heart_rate_point()])
def test_nonempty_incompatible_data_stays_distinct_from_empty(point):
    report, _ = _run_pages([{"dataPoints": [point]}])
    stream = report.streams[0]
    assert stream.search_status == "records_found"
    assert stream.schema_status == "unsupported_or_incomplete"
    assert stream.sampled_record_count == 1
    assert stream.found_dates_utc == ()


def test_range_end_is_exclusive_and_fractional_counts_are_not_rounded():
    point = _steps_point()
    point["steps"]["interval"]["startTime"] = "2026-10-02T01:00:00Z"
    point["steps"]["interval"]["endTime"] = "2026-10-02T02:00:00Z"
    report, _ = _run_pages([{"dataPoints": [point]}])
    assert report.streams[0].schema_status == "unsupported_or_incomplete"
    raw = json.dumps({"dataPoints": [_steps_point()]}).replace(
        '"count": "1"', '"count": 1.00000000000000000001'
    )
    report, _ = _run_pages([httpx.Response(200, content=raw.encode())])
    assert report.streams[0].schema_status == "unsupported_or_incomplete"


@pytest.mark.parametrize("status", [201, 204, 301, 401, 403, 429, 500])
def test_non_200_metric_response_is_never_empty_or_followed(status):
    report, requests = _run_pages(
        [httpx.Response(status, json={}, headers={"Location": "https://untrusted.invalid/"})]
    )
    assert len(requests) == 2
    assert report.streams[0].search_status not in {"no_records_in_range", "records_found"}
    if status in {401, 403}:
        assert report.streams[0].access_status == "api_access_denied"


@pytest.mark.parametrize("identity_status", [201, 204, 301, 401, 403, 500])
def test_non_200_identity_stops_before_metric_queries(identity_status):
    report, requests = _run_pages([], identity_status=identity_status)
    assert len(requests) == 1
    assert report.identity_status != "linked"


@pytest.mark.parametrize(
    "grant_change",
    [
        {"granted_scopes": None},
        {"granted_scopes": frozenset()},
        {"expires_at": 0},
        {"expires_at": float("nan")},
    ],
)
def test_unverified_missing_or_expired_grant_does_not_request(grant_change):
    report, requests = _run_pages([], grant=replace(_grant(), **grant_change))
    assert not requests
    assert all(s.search_status == "not_checked" for s in report.streams)


def test_grant_expiry_after_identity_stops_before_metric_query(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("app.google_discovery.time.time", lambda: now[0])
    requests = []

    def handler(request):
        requests.append(request)
        now[0] = 200.0
        return httpx.Response(200, json={"healthUserId": HEALTH_USER_ID})

    report = discover_google_health_dates(
        OAuthGrant(ACCESS_TOKEN, 150.0, frozenset(GOOGLE_HEALTH_SCOPES)),
        date(2026, 10, 1),
        date(2026, 10, 2),
        transport=httpx.MockTransport(handler),
    )
    assert len(requests) == 1
    assert all(s.access_status == "authorization_expired" for s in report.streams)
    assert report.exit_status == 1


def test_response_bound_and_invalid_json_remain_incomplete():
    for raw in (b"x" * (1024 * 1024 + 1), b"{broken", b"[" * 10000):
        report, _ = _run_pages([httpx.Response(200, content=raw)])
        assert report.streams[0].search_status in {"incomplete", "api_unavailable"}


@pytest.mark.parametrize(
    "start,end",
    [
        (date(2026, 10, 1), date(2026, 10, 1)),
        (date(2026, 10, 2), date(2026, 10, 1)),
        (date(2020, 1, 1), date(2026, 1, 1)),
        ("2026-10-01", date(2026, 10, 2)),
    ],
)
def test_invalid_range_is_rejected_before_network(start, end):
    def handler(request):
        pytest.fail("unexpected request")

    with pytest.raises(GoogleProbeConfigurationError):
        discover_google_health_dates(_grant(), start, end, transport=httpx.MockTransport(handler))
