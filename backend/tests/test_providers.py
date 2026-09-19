from __future__ import annotations

import uuid

import httpx
import pytest

from app.ingestion import parse_synthetic_archive
from app.providers import (
    GoogleHealthV4Adapter,
    ProviderProtocolError,
    ProviderUnavailableError,
    build_mock_archive,
    map_google_heart_rate,
    map_google_sleep,
    map_google_steps,
)


def test_mock_provider_is_deterministic_and_uses_the_supported_archive_contract() -> None:
    connection_id = uuid.UUID("12345678-1234-5678-1234-567812345678")

    first = build_mock_archive(connection_id)
    second = build_mock_archive(connection_id)
    parsed = parse_synthetic_archive(first)

    assert first == second
    assert parsed.source_label == "fieldwork-mock"
    assert len(parsed.steps) == 1
    assert len(parsed.heart_rate) == 2
    assert len(parsed.sleep_sessions) == 1


def test_google_schema_mapping_preserves_offsets_and_does_not_assume_optional_name_is_present() -> (
    None
):
    steps = map_google_steps(
        {
            "steps": {
                "interval": {
                    "startTime": "2026-03-08T09:00:00-07:00",
                    "endTime": "2026-03-08T09:30:00-07:00",
                    "startUtcOffset": "-25200s",
                    "endUtcOffset": "-25200s",
                },
                "count": "123",
            },
            "updateTime": "2026-03-08T17:00:00Z",
        },
        source_origin="google-health-private-source",
    )
    heart_rate = map_google_heart_rate(
        {
            "heartRate": {
                "sampleTime": {"physicalTime": "2026-11-01T01:30:00-07:00"},
                "utcOffset": "-25200s",
                "beatsPerMinute": "72",
            },
            "updateTime": "2026-11-01T08:30:01Z",
        },
        source_origin="google-health-private-source",
    )
    sleep = map_google_sleep(
        {
            "name": "users/me/dataPoints/private-resource-id",
            "sleep": {
                "interval": {
                    "startTime": "2026-11-01T00:30:00-07:00",
                    "endTime": "2026-11-01T01:30:00-08:00",
                    "startUtcOffset": "-25200s",
                    "endUtcOffset": "-28800s",
                },
                "type": "STAGES",
                "metadata": {"processed": True, "stagesStatus": "AVAILABLE"},
                "summary": {"minutesAsleep": "90"},
                "stages": [
                    {
                        "startTime": "2026-11-01T00:30:00-07:00",
                        "endTime": "2026-11-01T01:30:00-08:00",
                        "startUtcOffset": "-25200s",
                        "endUtcOffset": "-28800s",
                        "type": "LIGHT",
                    }
                ],
            },
            "updateTime": "2026-11-01T09:30:00Z",
        },
        source_origin="google-health-private-source",
    )

    assert steps.source_key.startswith("derived:steps:")
    assert steps.count == 123
    assert heart_rate.sample_time_utc.isoformat() == "2026-11-01T08:30:00+00:00"
    assert sleep.end_offset_seconds == -28_800
    assert sleep.stages[0].stage_type == "light"
    assert sleep.summary == {"asleep_minutes": 90}
    assert "private-resource-id" not in steps.source_key


def test_google_mapper_accepts_utc_zero_offsets_and_rejects_int64_overflow() -> None:
    point = {
        "steps": {
            "interval": {
                "startTime": "2026-03-08T01:30:00Z",
                "endTime": "2026-03-08T02:30:00Z",
                "startUtcOffset": "0s",
                "endUtcOffset": "0s",
            },
            "count": "1",
        }
    }
    mapped = map_google_steps(point, source_origin="google-health-private-source")
    assert mapped.start_offset_seconds == 0
    assert mapped.end_offset_seconds == 0

    point["steps"]["count"] = str(2**63)
    with pytest.raises(ProviderProtocolError, match="signed 64-bit"):
        map_google_steps(point, source_origin="google-health-private-source")


def test_google_adapter_has_bounded_pagination_and_explicit_unavailable_mode() -> None:
    unavailable = GoogleHealthV4Adapter(enabled=False)
    with pytest.raises(ProviderUnavailableError, match="OAuth"):
        unavailable.require_available()

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        token = request.url.params.get("pageToken")
        if token is None:
            return httpx.Response(
                200, json={"dataPoints": [{"name": "one"}], "nextPageToken": "next"}
            )
        return httpx.Response(200, json={"dataPoints": [{"name": "two"}]})

    adapter = GoogleHealthV4Adapter(enabled=True, base_url="https://controlled.example/v4")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        points = adapter.list_data_points(
            client,
            "steps",
            filter_expression="steps.interval.start_time >= 2026-01-01T00:00:00Z",
        )

    assert [point["name"] for point in points] == ["one", "two"]
    assert calls[0].url.path.endswith("/users/me/dataTypes/steps/dataPoints")
    assert calls[0].url.params["pageSize"] == "10000"
    assert calls[1].url.params["pageToken"] == "next"

    looping = GoogleHealthV4Adapter(
        enabled=True, base_url="https://controlled.example/v4", max_pages=1
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ProviderProtocolError, match="page limit"):
            looping.list_data_points(
                client, "steps", filter_expression="steps.interval.start_time >= now"
            )
