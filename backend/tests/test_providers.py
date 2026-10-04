from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from time import struct_time
from unittest.mock import patch

import httpx
import pytest

from app.ingestion import parse_synthetic_archive
from app.providers import (
    GoogleHealthV4Adapter,
    ProviderProtocolError,
    ProviderUnavailableError,
    build_google_health_filter,
    build_mock_archive,
    map_google_heart_rate,
    map_google_sleep,
    map_google_steps,
)


def test_mock_provider_is_deterministic_and_uses_the_supported_archive_contract() -> None:
    connection_id = uuid.UUID("12345678-1234-5678-1234-567812345678")

    with patch(
        "zipfile.time.localtime",
        return_value=struct_time((2026, 3, 8, 1, 0, 0, 0, 67, -1)),
    ):
        first = build_mock_archive(connection_id)
    with patch(
        "zipfile.time.localtime",
        return_value=struct_time((2026, 3, 8, 1, 0, 2, 0, 67, -1)),
    ):
        second = build_mock_archive(connection_id)
    parsed = parse_synthetic_archive(first)

    assert first == second
    assert parsed.source_label == "fieldwork-mock"
    assert len(parsed.steps) == 1
    assert len(parsed.heart_rate) == 2
    assert len(parsed.sleep_sessions) == 1


def test_google_schema_mapping_uses_observed_offsets_and_actual_sleep_nesting() -> None:
    steps = map_google_steps(
        {
            "steps": {
                "interval": {
                    "startTime": "2026-03-08T16:00:00Z",
                    "endTime": "2026-03-08T16:30:00Z",
                    "startUtcOffset": "-25200s",
                    "endUtcOffset": "-25200s",
                },
                "count": "123",
            },
        },
        source_origin="google-health-private-source",
    )
    heart_rate = map_google_heart_rate(
        {
            "heartRate": {
                "sampleTime": {
                    "physicalTime": "2026-03-08T02:30:00Z",
                    "utcOffset": "-25200s",
                },
                "beatsPerMinute": "72",
            },
        },
        source_origin="google-health-private-source",
    )
    sleep = map_google_sleep(
        {
            "name": "users/me/dataPoints/private-resource-id",
            "sleep": {
                "interval": {
                    "startTime": "2026-03-08T06:00:00Z",
                    "endTime": "2026-03-08T14:00:00Z",
                    "startUtcOffset": "-25200s",
                    "endUtcOffset": "-25200s",
                },
                "type": "CLASSIC",
                "metadata": {"processed": True, "stagesStatus": "REJECTED_COVERAGE"},
                "summary": {"minutesAsleep": "420"},
                "createTime": "2026-03-08T14:30:00Z",
                "updateTime": "2026-03-08T15:30:00Z",
                "stages": [
                    {
                        "startTime": "2026-03-08T06:00:00Z",
                        "endTime": "2026-03-08T13:00:00Z",
                        "startUtcOffset": "-25200s",
                        "endUtcOffset": "-25200s",
                        "type": "ASLEEP",
                    },
                    {
                        "startTime": "2026-03-08T13:00:00Z",
                        "endTime": "2026-03-08T14:00:00Z",
                        "startUtcOffset": "-25200s",
                        "endUtcOffset": "-25200s",
                        "type": "RESTLESS",
                    },
                ],
            },
        },
        source_origin="google-health-private-source",
    )
    pending_sleep = map_google_sleep(
        {
            "sleep": {
                "interval": {
                    "startTime": "2026-03-09T06:00:00Z",
                    "endTime": "2026-03-09T14:00:00Z",
                    "startUtcOffset": "-25200s",
                    "endUtcOffset": "-25200s",
                },
                "type": "STAGES",
                "metadata": {"processed": False, "stagesStatus": "STAGES_STATE_UNSPECIFIED"},
                "createTime": "2026-03-09T14:01:00Z",
                "stages": [],
            }
        },
        source_origin="google-health-private-source",
    )

    assert steps.source_key.startswith("derived:steps:")
    assert steps.count == 123
    assert steps.local_date == date(2026, 3, 8)
    assert heart_rate.sample_time_utc.isoformat() == "2026-03-08T02:30:00+00:00"
    assert heart_rate.local_date == date(2026, 3, 7)
    assert sleep.end_offset_seconds == -25_200
    assert sleep.end_local_date == date(2026, 3, 8)
    assert sleep.sleep_type == "classic"
    assert sleep.stages_status == "available"
    assert [stage.stage_type for stage in sleep.stages] == ["asleep", "restless"]
    assert sleep.summary == {"asleep_minutes": 420}
    assert sleep.source_revision == int(
        datetime(2026, 3, 8, 15, 30, tzinfo=UTC).timestamp() * 1_000_000
    )
    assert pending_sleep.stages_status == "pending"
    assert pending_sleep.stages == ()
    assert "private-resource-id" not in sleep.source_key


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
        return httpx.Response(200, json={"dataPoints": [{"name": "two"}], "nextPageToken": ""})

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


def test_google_reconcile_uses_wearables_and_hashes_reconciled_sleep_identity() -> None:
    calls: list[httpx.Request] = []
    data_point_name = "users/me/dataTypes/sleep/dataPoints/private-sleep-id"

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "dataPoints": [
                    {
                        "dataPointName": data_point_name,
                        "sleep": {
                            "interval": {
                                "startTime": "2026-03-08T06:00:00Z",
                                "endTime": "2026-03-08T14:00:00Z",
                                "startUtcOffset": "-25200s",
                                "endUtcOffset": "-25200s",
                            },
                            "type": "CLASSIC",
                            "metadata": {"processed": True, "stagesStatus": "SUCCEEDED"},
                        },
                    }
                ],
                "nextPageToken": "",
            },
        )

    adapter = GoogleHealthV4Adapter(enabled=True, base_url="https://controlled.example/v4")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        points = adapter.reconcile_data_points(
            client,
            "sleep",
            filter_expression='sleep.interval.end_time >= "2026-03-08T00:00:00Z"',
        )

    mapped = map_google_sleep(points[0], source_origin="google-health-private-source")
    assert calls[0].url.path.endswith("/users/me/dataTypes/sleep/dataPoints:reconcile")
    assert calls[0].url.params["dataSourceFamily"] == "users/me/dataSourceFamilies/google-wearables"
    assert (
        mapped.source_key == f"private-name:{hashlib.sha256(data_point_name.encode()).hexdigest()}"
    )
    assert data_point_name not in mapped.source_key


@pytest.mark.parametrize(
    ("data_type", "field"),
    [
        ("steps", "steps.interval.start_time"),
        ("heart-rate", "heart_rate.sample_time.physical_time"),
        ("sleep", "sleep.interval.end_time"),
    ],
)
def test_google_filter_builder_emits_quoted_half_open_utc_ranges(
    data_type: str, field: str
) -> None:
    start = datetime(2026, 3, 8, 17, tzinfo=timezone(timedelta(hours=-7)))
    end = datetime(2026, 3, 9, 17, tzinfo=timezone(timedelta(hours=-7)))

    assert build_google_health_filter(data_type, start, end) == (
        f'{field} >= "2026-03-09T00:00:00Z" AND {field} < "2026-03-10T00:00:00Z"'
    )


@pytest.mark.parametrize(
    ("data_type", "start", "end"),
    [
        ("unknown", datetime(2026, 3, 8, tzinfo=UTC), datetime(2026, 3, 9, tzinfo=UTC)),
        ("steps", datetime(2026, 3, 8), datetime(2026, 3, 9, tzinfo=UTC)),
        (
            "steps",
            datetime(2026, 3, 9, tzinfo=UTC),
            datetime(2026, 3, 8, tzinfo=UTC),
        ),
        (
            "steps",
            datetime(2026, 3, 8, tzinfo=UTC),
            datetime(2026, 3, 8, tzinfo=UTC),
        ),
    ],
)
def test_google_filter_builder_rejects_unsupported_or_nonpositive_ranges(
    data_type: str, start: datetime, end: datetime
) -> None:
    with pytest.raises(ProviderProtocolError):
        build_google_health_filter(data_type, start, end)


@pytest.mark.parametrize("next_page_token", [None, ""])
def test_google_reconcile_accepts_an_empty_complete_response(next_page_token: str | None) -> None:
    response: dict[str, object] = {"dataPoints": []}
    if next_page_token is not None:
        response["nextPageToken"] = next_page_token
    adapter = GoogleHealthV4Adapter(enabled=True, base_url="https://controlled.example/v4")
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=response))
    ) as client:
        assert adapter.reconcile_data_points(client, "steps", filter_expression="safe-filter") == []


def test_google_adapter_rejects_repeated_page_tokens() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"dataPoints": [], "nextPageToken": "loop"})

    adapter = GoogleHealthV4Adapter(
        enabled=True, base_url="https://controlled.example/v4", max_pages=3
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ProviderProtocolError, match="repeated page token"):
            adapter.list_data_points(client, "steps", filter_expression="safe-filter")

    assert calls == 2


def test_google_adapter_rejects_oversized_page_and_total_point_responses() -> None:
    oversized = GoogleHealthV4Adapter(
        enabled=True,
        base_url="https://controlled.example/v4",
        max_page_response_bytes=32,
    )
    private_response_marker = "private-response-marker"
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                content=(f'{{"dataPoints":[],"metadata":"{private_response_marker}"}}').encode(),
            )
        )
    ) as client:
        with pytest.raises(ProviderProtocolError) as error:
            oversized.list_data_points(client, "steps", filter_expression="safe-filter")
    assert private_response_marker not in str(error.value)

    too_many = GoogleHealthV4Adapter(
        enabled=True,
        base_url="https://controlled.example/v4",
        max_total_points=1,
    )
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"dataPoints": [{}, {}]})
        )
    ) as client:
        with pytest.raises(ProviderProtocolError, match="point limit"):
            too_many.reconcile_data_points(client, "steps", filter_expression="safe-filter")


def test_google_adapter_rejects_redirects_and_malformed_json_without_echoing_private_data() -> None:
    requests: list[httpx.Request] = []
    private_location = "https://private.example/private-redirect-marker"

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "controlled.example":
            return httpx.Response(302, headers={"location": private_location})
        return httpx.Response(200, json={"dataPoints": [{"private": "redirected"}]})

    adapter = GoogleHealthV4Adapter(enabled=True, base_url="https://controlled.example/v4")
    with httpx.Client(
        follow_redirects=True, transport=httpx.MockTransport(redirect_handler)
    ) as client:
        with pytest.raises(ProviderProtocolError) as error:
            adapter.list_data_points(
                client, "steps", filter_expression="private-request-filter-marker"
            )
    assert len(requests) == 1
    assert private_location not in str(error.value)
    assert "private-request-filter-marker" not in str(error.value)

    private_json_marker = "private-json-marker"
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=private_json_marker.encode())
        )
    ) as client:
        with pytest.raises(ProviderProtocolError) as error:
            adapter.list_data_points(client, "steps", filter_expression="safe-filter")
    assert private_json_marker not in str(error.value)

    deeply_nested_json = ("[" * 2_000 + "]" * 2_000).encode()
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=deeply_nested_json)
        )
    ) as client:
        with pytest.raises(ProviderProtocolError, match="invalid JSON"):
            adapter.list_data_points(client, "steps", filter_expression="safe-filter")


@pytest.mark.parametrize(
    ("count", "expected"),
    [("1", 1), (1, 1), (1.0, 1), ("1.0", 1), ("1e2", 100)],
)
def test_google_steps_accepts_lossless_protojson_integer_representations(
    count: object, expected: int
) -> None:
    assert (
        map_google_steps(_google_steps_point(count=count), source_origin="google-health").count
        == expected
    )


def test_google_steps_treats_an_omitted_count_as_a_recorded_true_zero() -> None:
    point = _google_steps_point()
    del point["steps"]["count"]

    assert map_google_steps(point, source_origin="google-health").count == 0


@pytest.mark.parametrize("numeric_literal", ["1.0000000000000001", "1e-400"])
def test_google_adapter_preserves_fractional_json_numbers_for_steps(
    numeric_literal: str,
) -> None:
    point = _reconciled_step_from_json_numeric_literal(numeric_literal)

    with pytest.raises(ProviderProtocolError):
        map_google_steps(point, source_origin="google-health")


@pytest.mark.parametrize(("numeric_literal", "expected"), [("1.0", 1), ("1e2", 100)])
def test_google_adapter_accepts_integral_json_numbers_for_steps(
    numeric_literal: str, expected: int
) -> None:
    point = _reconciled_step_from_json_numeric_literal(numeric_literal)

    assert map_google_steps(point, source_origin="google-health").count == expected


def test_google_adapter_rejects_an_unparseable_json_decimal_exponent() -> None:
    adapter = GoogleHealthV4Adapter(enabled=True, base_url="https://controlled.example/v4")
    response_body = _google_steps_response_body("1e10000000000000000000")
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=response_body))
    ) as client:
        with pytest.raises(ProviderProtocolError, match="invalid JSON"):
            adapter.reconcile_data_points(client, "steps", filter_expression="safe-filter")


@pytest.mark.parametrize(
    "count",
    [
        True,
        -1,
        1.5,
        "1.5",
        float("nan"),
        float("inf"),
        str(2**63),
        "1e999999999",
        1_000_001,
    ],
)
def test_google_steps_rejects_nonintegral_or_out_of_range_counts(count: object) -> None:
    with pytest.raises(ProviderProtocolError):
        map_google_steps(_google_steps_point(count=count), source_origin="google-health")


@pytest.mark.parametrize(("bpm", "expected"), [("1", 1), (300, 300), (72.0, 72), ("72.0", 72)])
def test_google_heart_rate_accepts_raw_integer_values_in_documented_range(
    bpm: object, expected: int
) -> None:
    assert (
        map_google_heart_rate(
            _google_heart_rate_point(bpm=bpm), source_origin="google-health"
        ).beats_per_minute
        == expected
    )


@pytest.mark.parametrize("bpm", [None, 0, 301, True, 72.5, float("nan"), float("inf")])
def test_google_heart_rate_rejects_missing_or_nonraw_bounded_values(bpm: object) -> None:
    with pytest.raises(ProviderProtocolError):
        map_google_heart_rate(_google_heart_rate_point(bpm=bpm), source_origin="google-health")


def test_google_mapper_does_not_substitute_aggregate_hr_for_a_raw_sample() -> None:
    with pytest.raises(ProviderProtocolError, match="heartRate"):
        map_google_heart_rate(
            {"metricsSummary": {"averageHeartRateBeatsPerMinute": 72.5}},
            source_origin="google-health",
        )


def test_google_mapper_requires_observed_whole_second_offsets_without_defaulting_to_utc() -> None:
    point = _google_steps_point(start_offset="0.000s", end_offset="-25200.000000000s")
    mapped = map_google_steps(point, source_origin="google-health")
    assert mapped.start_offset_seconds == 0
    assert mapped.end_offset_seconds == -25_200

    del point["steps"]["interval"]["startUtcOffset"]
    with pytest.raises(ProviderProtocolError, match="startUtcOffset"):
        map_google_steps(point, source_origin="google-health")

    for invalid_offset in ("0.5s", "0.0000000001s"):
        point = _google_steps_point(start_offset=invalid_offset)
        with pytest.raises(ProviderProtocolError, match="whole-second"):
            map_google_steps(point, source_origin="google-health")


def test_google_mapper_keeps_unknown_sleep_types_explicitly_unsupported() -> None:
    with pytest.raises(ProviderProtocolError, match="sleep.type"):
        map_google_sleep(_google_sleep_point(sleep_type="UNKNOWN"), source_origin="google-health")


def _google_steps_point(
    count: object = "1", *, start_offset: str = "0s", end_offset: str = "0s"
) -> dict[str, object]:
    return {
        "steps": {
            "interval": {
                "startTime": "2026-03-08T01:00:00Z",
                "endTime": "2026-03-08T02:00:00Z",
                "startUtcOffset": start_offset,
                "endUtcOffset": end_offset,
            },
            "count": count,
        }
    }


def _reconciled_step_from_json_numeric_literal(numeric_literal: str) -> dict[str, object]:
    response_body = _google_steps_response_body(numeric_literal)
    adapter = GoogleHealthV4Adapter(enabled=True, base_url="https://controlled.example/v4")
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=response_body))
    ) as client:
        return adapter.reconcile_data_points(client, "steps", filter_expression="safe-filter")[0]


def _google_steps_response_body(numeric_literal: str) -> bytes:
    return (
        '{"dataPoints":[{"steps":{"interval":'
        '{"startTime":"2026-03-08T01:00:00Z",'
        '"endTime":"2026-03-08T02:00:00Z",'
        '"startUtcOffset":"0s","endUtcOffset":"0s"},'
        '"count":' + numeric_literal + "}}]}"
    ).encode()


def _google_heart_rate_point(bpm: object = "72") -> dict[str, object]:
    return {
        "heartRate": {
            "sampleTime": {"physicalTime": "2026-03-08T01:00:00Z", "utcOffset": "0s"},
            "beatsPerMinute": bpm,
        }
    }


def _google_sleep_point(sleep_type: str = "CLASSIC") -> dict[str, object]:
    return {
        "sleep": {
            "interval": {
                "startTime": "2026-03-08T01:00:00Z",
                "endTime": "2026-03-08T09:00:00Z",
                "startUtcOffset": "0s",
                "endUtcOffset": "0s",
            },
            "type": sleep_type,
            "metadata": {"processed": True, "stagesStatus": "SUCCEEDED"},
        }
    }
