from __future__ import annotations

import logging
import os
import queue
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.google_probe import (
    DEFAULT_LOOPBACK_REDIRECT_URI,
    GOOGLE_AUTHORIZATION_ENDPOINT,
    GOOGLE_HEALTH_API_BASE_URL,
    GOOGLE_HEALTH_SCOPES,
    GOOGLE_TOKEN_ENDPOINT,
    GoogleProbeAuthorizationError,
    GoogleProbeCallbackError,
    GoogleProbeCancelled,
    GoogleProbeConfigurationError,
    GoogleProbeCredentials,
    LoopbackCallbackServer,
    OAuthGrant,
    authorize_google_health,
    build_google_oauth_flow,
    diagnostic_main,
    exchange_google_authorization_code,
    load_google_probe_credentials,
    probe_google_health_day,
    render_probe_report,
    utc_day_window,
)

CLIENT_ID = "probe-test.apps.googleusercontent.com"
CLIENT_SECRET = "probe-client-secret-sentinel"
ACCESS_TOKEN = "probe-access-token-sentinel"
HEALTH_USER_ID = "private-health-user-sentinel"
STATE = "state-sentinel"
CODE_VERIFIER = "v" * 64
PAGE_TOKEN = "private-page-token-sentinel"
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
PROBE_SCRIPT = REPOSITORY_ROOT / "scripts" / "google-health-probe.py"


def _credentials() -> GoogleProbeCredentials:
    return GoogleProbeCredentials(
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        redirect_uri=DEFAULT_LOOPBACK_REDIRECT_URI,
    )


def _flow():
    return build_google_oauth_flow(
        _credentials(),
        state=STATE,
        code_verifier=CODE_VERIFIER,
    )


def _token_payload(
    *, scope: object = " ".join(GOOGLE_HEALTH_SCOPES), **overrides: object
) -> dict[str, object]:
    payload: dict[str, object] = {
        "access_token": ACCESS_TOKEN,
        "token_type": "Bearer",
        "expires_in": 3600,
        "scope": scope,
    }
    payload.update(overrides)
    return payload


def _token_transport(
    payload: object,
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
    stream: httpx.SyncByteStream | None = None,
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if stream is not None:
            return httpx.Response(status_code, headers=headers, stream=stream)
        if isinstance(payload, bytes):
            return httpx.Response(status_code, headers=headers, content=payload)
        return httpx.Response(status_code, headers=headers, json=payload)

    return httpx.MockTransport(handler), requests


def _grant(*, scopes: frozenset[str] | None = frozenset(GOOGLE_HEALTH_SCOPES)) -> OAuthGrant:
    return OAuthGrant(
        access_token=ACCESS_TOKEN,
        expires_at=time.time() + 3600,
        granted_scopes=scopes,
    )


def _steps_point() -> dict[str, object]:
    return {
        "steps": {
            "interval": {
                "startTime": "2026-10-01T01:00:00Z",
                "endTime": "2026-10-01T02:00:00Z",
                "startUtcOffset": "0s",
                "endUtcOffset": "0s",
            },
            "count": "1",
        }
    }


def _heart_rate_point() -> dict[str, object]:
    return {
        "heartRate": {
            "sampleTime": {"physicalTime": "2026-10-01T03:00:00Z", "utcOffset": "0s"},
            "beatsPerMinute": "72",
        }
    }


def _sleep_point(*, sleep_type: str = "CLASSIC") -> dict[str, object]:
    return {
        "sleep": {
            "interval": {
                "startTime": "2026-10-01T04:00:00Z",
                "endTime": "2026-10-01T10:00:00Z",
                "startUtcOffset": "0s",
                "endUtcOffset": "0s",
            },
            "type": sleep_type,
            "metadata": {"processed": True, "stagesStatus": "SUCCEEDED"},
        }
    }


def _health_transport(
    *,
    identity: object | None = None,
    identity_status: int = 200,
    points: dict[str, object] | None = None,
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    requests: list[httpx.Request] = []
    identity_payload = {"healthUserId": HEALTH_USER_ID} if identity is None else identity
    data_points = points or {}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["authorization"] == f"Bearer {ACCESS_TOKEN}"
        if request.url.path == "/v4/users/me/identity":
            return httpx.Response(identity_status, json=identity_payload)
        for stream, payload in data_points.items():
            if request.url.path.endswith(f"/dataTypes/{stream}/dataPoints:reconcile"):
                return httpx.Response(200, json=payload)
        return httpx.Response(404, json={"error": {"message": "private error sentinel"}})

    return httpx.MockTransport(handler), requests


def test_credentials_are_loaded_only_from_the_three_explicit_environment_values() -> None:
    env = {
        "GOOGLE_OAUTH_CLIENT_ID": CLIENT_ID,
        "GOOGLE_OAUTH_CLIENT_SECRET": CLIENT_SECRET,
        "GOOGLE_OAUTH_REDIRECT_URI": DEFAULT_LOOPBACK_REDIRECT_URI,
        "DATABASE_URL": "postgresql://should-not-be-read",
    }

    assert load_google_probe_credentials(env) == _credentials()

    for missing in (
        "GOOGLE_OAUTH_CLIENT_ID",
        "GOOGLE_OAUTH_CLIENT_SECRET",
        "GOOGLE_OAUTH_REDIRECT_URI",
    ):
        incomplete = dict(env)
        del incomplete[missing]
        with pytest.raises(GoogleProbeConfigurationError):
            load_google_probe_credentials(incomplete)

    with pytest.raises(GoogleProbeConfigurationError):
        load_google_probe_credentials(
            {
                "GOOGLE_OAUTH_CLIENT_ID": CLIENT_ID,
                "GOOGLE_OAUTH_CLIENT_SECRET": CLIENT_SECRET,
                "GOOGLE_OAUTH_REDIRECT_URI": "http://localhost:8765/oauth/callback",
            }
        )


def test_flow_uses_the_fixed_google_endpoints_read_scopes_and_explicit_pkce() -> None:
    flow = _flow()

    authorization_url, returned_state = flow.authorization_url(
        access_type="online",
        include_granted_scopes="false",
    )
    parsed = urlsplit(authorization_url)
    query = parse_qs(parsed.query, keep_blank_values=True)

    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == GOOGLE_AUTHORIZATION_ENDPOINT
    assert flow.client_config["token_uri"] == GOOGLE_TOKEN_ENDPOINT
    assert returned_state == STATE
    assert query["state"] == [STATE]
    assert set(query["scope"][0].split()) == set(GOOGLE_HEALTH_SCOPES)
    assert query["access_type"] == ["online"]
    assert query["include_granted_scopes"] == ["false"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"]
    assert "profile" not in query["scope"][0]
    assert "email" not in query["scope"][0]


def test_real_oauth_flow_exchanges_a_code_with_pkce_without_network_options_as_form_fields() -> (
    None
):
    transport, requests = _token_transport(_token_payload())

    grant = exchange_google_authorization_code(
        _flow(), "authorization-code-sentinel", transport=transport
    )

    assert grant.access_token == ACCESS_TOKEN
    assert grant.granted_scopes == frozenset(GOOGLE_HEALTH_SCOPES)
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == GOOGLE_TOKEN_ENDPOINT
    assert request.method == "POST"
    form = parse_qs(request.content.decode("utf-8"), keep_blank_values=True)
    assert form["code"] == ["authorization-code-sentinel"]
    assert form["code_verifier"] == [CODE_VERIFIER]
    assert "stream" not in form
    assert "allow_redirects" not in form


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            _token_payload(scope=GOOGLE_HEALTH_SCOPES[0]),
            frozenset({GOOGLE_HEALTH_SCOPES[0]}),
        ),
        (_token_payload(scope=""), frozenset()),
        (
            {
                "access_token": ACCESS_TOKEN,
                "token_type": "Bearer",
                "expires_in": 3600,
            },
            None,
        ),
        (_token_payload(scope=None), None),
        (_token_payload(scope=[GOOGLE_HEALTH_SCOPES[0]]), None),
    ],
)
def test_real_oauth_flow_preserves_only_the_scope_value_returned_by_google(
    payload: dict[str, object], expected: frozenset[str] | None
) -> None:
    transport, _ = _token_transport(payload)

    grant = exchange_google_authorization_code(
        _flow(), "authorization-code-sentinel", transport=transport
    )

    assert grant.granted_scopes == expected


@pytest.mark.parametrize(
    "payload",
    [
        _token_payload(access_token=""),
        _token_payload(token_type="MAC"),
        _token_payload(expires_in=0),
        _token_payload(expires_at=float("inf")),
        {
            "access_token": ACCESS_TOKEN,
            "token_type": "Bearer",
            "scope": " ".join(GOOGLE_HEALTH_SCOPES),
        },
    ],
)
def test_real_oauth_flow_rejects_invalid_bearer_token_or_expiry_without_echoing_it(
    payload: dict[str, object], capsys: pytest.CaptureFixture[str]
) -> None:
    transport, _ = _token_transport(payload)

    with pytest.raises(GoogleProbeAuthorizationError) as error:
        exchange_google_authorization_code(
            _flow(), "authorization-code-sentinel", transport=transport
        )

    rendered = f"{error.value}\n{capsys.readouterr().out}\n{capsys.readouterr().err}"
    assert ACCESS_TOKEN not in rendered
    assert CLIENT_SECRET not in rendered


@pytest.mark.parametrize("status_code", [302, 307])
def test_token_redirects_are_rejected_before_requests_can_follow_them(status_code: int) -> None:
    transport, requests = _token_transport({}, status_code=status_code, headers={"location": "x"})

    with pytest.raises(GoogleProbeAuthorizationError):
        exchange_google_authorization_code(
            _flow(), "authorization-code-sentinel", transport=transport
        )

    assert len(requests) == 1


@pytest.mark.parametrize("status_code", [400, 500])
def test_token_error_status_cannot_be_parsed_as_a_successful_grant(status_code: int) -> None:
    transport, _ = _token_transport(_token_payload(), status_code=status_code)

    with pytest.raises(GoogleProbeAuthorizationError) as error:
        exchange_google_authorization_code(
            _flow(),
            "authorization-code-sentinel",
            transport=transport,
        )

    assert ACCESS_TOKEN not in str(error.value)


class _ChunkedBody(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    def __iter__(self) -> Iterator[bytes]:
        yield from self._chunks

    def close(self) -> None:
        return None


def test_token_response_is_bounded_even_when_chunked() -> None:
    oversized = _ChunkedBody([b"{" + b"x" * (64 * 1024), b"}"])
    transport, _ = _token_transport({}, stream=oversized)

    with pytest.raises(GoogleProbeAuthorizationError):
        exchange_google_authorization_code(
            _flow(), "authorization-code-sentinel", transport=transport
        )


def test_unexpected_warning_from_the_real_oauth_session_is_a_controlled_failure() -> None:
    flow = _flow()

    def unexpected_warning(response: Any) -> Any:
        raise RuntimeWarning(f"unexpected {ACCESS_TOKEN}")

    flow.oauth2session.register_compliance_hook("access_token_response", unexpected_warning)
    transport, _ = _token_transport(_token_payload())

    with pytest.raises(GoogleProbeAuthorizationError) as error:
        exchange_google_authorization_code(flow, "authorization-code-sentinel", transport=transport)

    assert ACCESS_TOKEN not in str(error.value)


def test_oauth_debug_logging_is_suppressed_for_the_exchange_and_then_restored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    flow = _flow()
    logger = logging.getLogger("oauthlib")
    original_level = logger.level
    logger.setLevel(logging.DEBUG)

    def log_private_value(response: Any) -> Any:
        logger.debug("token response %s", ACCESS_TOKEN)
        return response

    flow.oauth2session.register_compliance_hook("access_token_response", log_private_value)
    transport, _ = _token_transport(_token_payload())
    with caplog.at_level(logging.DEBUG):
        exchange_google_authorization_code(flow, "authorization-code-sentinel", transport=transport)

    assert ACCESS_TOKEN not in caplog.text
    assert logger.level == logging.DEBUG
    logger.setLevel(original_level)


def test_authorization_suppresses_state_logging_for_the_real_oauth_url(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeCallbackServer:
        def __init__(self, *, expected_state: str, timeout_seconds: float) -> None:
            assert expected_state == STATE
            assert timeout_seconds > 0

        def __enter__(self) -> FakeCallbackServer:
            return self

        def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
            return None

        def wait_for_callback(self) -> str:
            return "authorization-code-sentinel"

    def token_urlsafe(length: int) -> str:
        return STATE if length == 32 else CODE_VERIFIER

    logger = logging.getLogger("requests_oauthlib.oauth2_session")
    original_level = logger.level
    logger.setLevel(logging.DEBUG)
    monkeypatch.setattr("app.google_probe.LoopbackCallbackServer", FakeCallbackServer)
    monkeypatch.setattr("app.google_probe.secrets.token_urlsafe", token_urlsafe)
    transport, _ = _token_transport(_token_payload())
    try:
        with caplog.at_level(logging.DEBUG):
            grant = authorize_google_health(
                _credentials(),
                browser_opener=lambda url: True,
                token_transport=transport,
            )
        assert logger.level == logging.DEBUG
    finally:
        logger.setLevel(original_level)

    assert grant.access_token == ACCESS_TOKEN
    assert STATE not in caplog.text


def test_oauth_exchange_does_not_mutate_oauthlib_environment_switches() -> None:
    keys = ("OAUTHLIB_INSECURE_TRANSPORT", "OAUTHLIB_RELAX_TOKEN_SCOPE")
    before = {key: os.environ.get(key) for key in keys}
    transport, _ = _token_transport(_token_payload())

    exchange_google_authorization_code(_flow(), "authorization-code-sentinel", transport=transport)

    assert {key: os.environ.get(key) for key in keys} == before


def test_diagnostic_main_redacts_fake_unexpected_errors_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs: list[str] = []

    def fail_authorization(credentials: GoogleProbeCredentials, **kwargs: object) -> OAuthGrant:
        raise RuntimeError(f"unexpected {ACCESS_TOKEN} {CLIENT_SECRET}")

    monkeypatch.setattr("app.google_probe.authorize_google_health", fail_authorization)

    exit_status = diagnostic_main(
        ["--date", "2026-10-01"],
        environ={
            "GOOGLE_OAUTH_CLIENT_ID": CLIENT_ID,
            "GOOGLE_OAUTH_CLIENT_SECRET": CLIENT_SECRET,
            "GOOGLE_OAUTH_REDIRECT_URI": DEFAULT_LOOPBACK_REDIRECT_URI,
        },
        output=outputs.append,
    )

    rendered = "\n".join(outputs)
    assert exit_status == 1
    assert "Traceback" not in rendered
    assert ACCESS_TOKEN not in rendered
    assert CLIENT_SECRET not in rendered


def test_diagnostic_main_requires_an_extended_iso_utc_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs: list[str] = []
    authorization_called = False

    def authorization_must_not_run(
        credentials: GoogleProbeCredentials, **kwargs: object
    ) -> OAuthGrant:
        nonlocal authorization_called
        authorization_called = True
        raise AssertionError("authorization must not start for an invalid date")

    monkeypatch.setattr("app.google_probe.authorize_google_health", authorization_must_not_run)

    exit_status = diagnostic_main(
        ["--date", "20261001"],
        environ={
            "GOOGLE_OAUTH_CLIENT_ID": CLIENT_ID,
            "GOOGLE_OAUTH_CLIENT_SECRET": CLIENT_SECRET,
            "GOOGLE_OAUTH_REDIRECT_URI": DEFAULT_LOOPBACK_REDIRECT_URI,
        },
        output=outputs.append,
    )

    assert exit_status == 1
    assert not authorization_called
    assert outputs == ['{"reason": "configuration_invalid", "result": "failed"}']


def test_probe_script_exposes_the_standalone_cli_without_loading_credentials() -> None:
    result = subprocess.run(
        [sys.executable, str(PROBE_SCRIPT), "--help"],
        cwd=REPOSITORY_ROOT,
        env={"PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "one-day, read-only Google Health schema diagnostic" in result.stdout
    assert CLIENT_SECRET not in f"{result.stdout}\n{result.stderr}"


def _run_wait(
    listener: LoopbackCallbackServer,
    result: queue.Queue[object],
    *,
    cancel: Callable[[], bool] | None = None,
) -> threading.Thread:
    def wait() -> None:
        try:
            result.put(listener.wait_for_callback(cancel=cancel))
        except BaseException as error:  # pragma: no cover - assertion inspects the value.
            result.put(error)

    worker = threading.Thread(target=wait)
    worker.start()
    return worker


def _request_callback(port: int, request_target: str, *, host: str | None = None) -> bytes:
    host_header = f"{host}:{port}" if host is not None else f"127.0.0.1:{port}"
    request = f"GET {request_target} HTTP/1.1\r\nHost: {host_header}\r\nConnection: close\r\n\r\n"
    with socket.create_connection(("127.0.0.1", port), timeout=1) as connection:
        connection.sendall(request.encode())
        return connection.recv(4096)


def test_loopback_callback_accepts_one_exact_state_code_and_emits_static_private_headers() -> None:
    with LoopbackCallbackServer(expected_state=STATE, timeout_seconds=1, port=0) as listener:
        result: queue.Queue[object] = queue.Queue()
        worker = _run_wait(listener, result)
        response = _request_callback(
            listener.port, f"/oauth/callback?state={STATE}&code=code-sentinel"
        )
        worker.join(timeout=1)

        assert result.get_nowait() == "code-sentinel"
        assert b"200 OK" in response
        assert b"Cache-Control: no-store" in response
        assert b"Referrer-Policy: no-referrer" in response
        assert b"code-sentinel" not in response
        assert b"state-sentinel" not in response
        with pytest.raises(GoogleProbeCallbackError):
            listener.wait_for_callback()

    assert listener.closed


@pytest.mark.parametrize(
    ("target", "host", "private_values"),
    [
        (f"/unexpected?state={STATE}&code=code-sentinel", None, (STATE, "code-sentinel")),
        (
            f"/oauth/callback?state={STATE}&state=again&code=code-sentinel",
            None,
            (STATE, "code-sentinel"),
        ),
        (
            f"/oauth/callback?state={STATE}&code=code-sentinel&code=again",
            None,
            (STATE, "code-sentinel"),
        ),
        ("/oauth/callback?code=code-sentinel", None, ("code-sentinel",)),
        (
            "/oauth/callback?state=stale-state-sentinel&code=stale-code-sentinel",
            None,
            ("stale-state-sentinel", "stale-code-sentinel"),
        ),
        (
            "/oauth/callback?state=stale-state-sentinel&error=access_denied",
            None,
            ("stale-state-sentinel",),
        ),
        ("http://[", None, ()),
        (
            f"/oauth/callback?state={STATE}&code=code-sentinel",
            "localhost",
            (STATE, "code-sentinel"),
        ),
    ],
)
def test_loopback_callback_rejects_bad_requests_and_keeps_waiting_for_the_current_callback(
    target: str, host: str | None, private_values: tuple[str, ...]
) -> None:
    with LoopbackCallbackServer(expected_state=STATE, timeout_seconds=1, port=0) as listener:
        result: queue.Queue[object] = queue.Queue()
        worker = _run_wait(listener, result)
        rejected = _request_callback(listener.port, target, host=host)

        assert b"400 Bad Request" in rejected
        assert b"latest sign-in link" in rejected
        assert not listener.closed
        assert worker.is_alive()
        for private_value in private_values:
            assert private_value.encode() not in rejected

        accepted = _request_callback(
            listener.port, f"/oauth/callback?state={STATE}&code=current-code-sentinel"
        )
        worker.join(timeout=1)

        assert not worker.is_alive()
        assert result.get_nowait() == "current-code-sentinel"
        assert b"200 OK" in accepted

    assert listener.closed


def test_loopback_callback_current_state_cancellation_closes_the_listener() -> None:
    with LoopbackCallbackServer(expected_state=STATE, timeout_seconds=1, port=0) as listener:
        result: queue.Queue[object] = queue.Queue()
        worker = _run_wait(listener, result)
        rejected = _request_callback(
            listener.port, f"/oauth/callback?state={STATE}&error=access_denied"
        )
        worker.join(timeout=1)

        assert not worker.is_alive()
        assert isinstance(result.get_nowait(), GoogleProbeCancelled)
        assert b"400 Bad Request" in rejected
        assert STATE.encode() not in rejected

    assert listener.closed


def test_loopback_callback_rejection_does_not_extend_its_absolute_deadline() -> None:
    class ControlledMonotonic:
        value = 0.0

        def __call__(self) -> float:
            return self.value

    clock = ControlledMonotonic()
    with LoopbackCallbackServer(
        expected_state=STATE,
        timeout_seconds=1,
        monotonic=clock,
        port=0,
    ) as listener:
        result: queue.Queue[object] = queue.Queue()
        worker = _run_wait(listener, result)
        rejected = _request_callback(
            listener.port,
            "/oauth/callback?state=stale-state-sentinel&code=stale-code-sentinel",
        )

        assert b"400 Bad Request" in rejected
        assert not listener.closed
        clock.value = 2.0
        worker.join(timeout=0.5)

        assert not worker.is_alive()
        outcome = result.get_nowait()
        assert isinstance(outcome, GoogleProbeCallbackError)
        assert "expired" in str(outcome)

    assert listener.closed


def test_loopback_callback_cancellation_and_expiry_close_the_listener() -> None:
    with LoopbackCallbackServer(expected_state=STATE, timeout_seconds=1, port=0) as listener:
        with pytest.raises(GoogleProbeCancelled):
            listener.wait_for_callback(cancel=lambda: True)

    with LoopbackCallbackServer(
        expected_state=STATE,
        timeout_seconds=1,
        monotonic=lambda: 10.0,
        started_monotonic=0.0,
        port=0,
    ) as expired:
        with pytest.raises(GoogleProbeCallbackError, match="expired"):
            expired.wait_for_callback()

    assert listener.closed
    assert expired.closed


def test_loopback_callback_cancels_while_a_client_holds_a_partial_request() -> None:
    cancelled = threading.Event()
    with LoopbackCallbackServer(expected_state=STATE, timeout_seconds=1, port=0) as listener:
        result: queue.Queue[object] = queue.Queue()
        worker = _run_wait(listener, result, cancel=cancelled.is_set)
        connection = socket.create_connection(("127.0.0.1", listener.port), timeout=1)
        try:
            connection.sendall(b"GET /oauth/callback?state=state-sentinel HTTP/1.1\r\n")
            cancelled.set()
            worker.join(timeout=0.5)
            assert not worker.is_alive()
            assert isinstance(result.get_nowait(), GoogleProbeCancelled)
        finally:
            connection.close()

    assert listener.closed


def test_loopback_callback_uses_an_absolute_deadline_for_a_slow_partial_request() -> None:
    with LoopbackCallbackServer(expected_state=STATE, timeout_seconds=0.15, port=0) as listener:
        result: queue.Queue[object] = queue.Queue()
        started = time.monotonic()
        worker = _run_wait(listener, result)
        connection = socket.create_connection(("127.0.0.1", listener.port), timeout=1)
        stop_trickle = threading.Event()
        sent_bytes = 0

        def trickle_request() -> None:
            nonlocal sent_bytes
            partial = b"GET /oauth/callback?state=state-sentinel HTTP/1.1\r\n"
            index = 0
            while not stop_trickle.is_set():
                try:
                    connection.send(bytes([partial[index % len(partial)]]))
                except OSError:
                    return
                sent_bytes += 1
                index += 1
                time.sleep(0.02)

        sender = threading.Thread(target=trickle_request)
        sender.start()
        try:
            worker.join(timeout=0.5)
            assert sent_bytes >= 3
            assert not worker.is_alive()
            assert time.monotonic() - started < 0.5
            assert isinstance(result.get_nowait(), GoogleProbeCallbackError)
        finally:
            stop_trickle.set()
            connection.close()
            sender.join(timeout=1)


def test_utc_day_window_is_aware_and_half_open() -> None:
    start, end = utc_day_window(date(2026, 10, 1))

    assert start == datetime(2026, 10, 1, tzinfo=UTC)
    assert end == datetime(2026, 10, 2, tzinfo=UTC)


def test_probe_does_not_read_when_scopes_are_missing_or_unverified() -> None:
    transport, requests = _health_transport()
    report = probe_google_health_day(
        _grant(scopes=None),
        date(2026, 10, 1),
        transport=transport,
    )

    assert report.identity_status == "not_attempted"
    assert not requests
    assert {stream.access_status for stream in report.streams} == {"unverified"}
    assert report.exit_status == 2


def test_probe_gates_each_stream_by_its_actual_granted_scope() -> None:
    transport, requests = _health_transport(points={"steps": {"dataPoints": [_steps_point()]}})
    report = probe_google_health_day(
        _grant(scopes=frozenset({GOOGLE_HEALTH_SCOPES[0]})),
        date(2026, 10, 1),
        transport=transport,
    )

    by_stream = {stream.data_type: stream for stream in report.streams}
    assert by_stream["steps"].schema_status == "schema_observed_compatible"
    assert by_stream["steps"].record_count == 1
    assert by_stream["heart-rate"].access_status == "not_granted"
    assert by_stream["sleep"].access_status == "not_granted"
    assert [request.url.path for request in requests] == [
        "/v4/users/me/identity",
        "/v4/users/me/dataTypes/steps/dataPoints:reconcile",
    ]
    assert report.exit_status == 2


def test_probe_distinguishes_an_accessible_empty_day_from_observed_compatible_schema() -> None:
    transport, _ = _health_transport(
        points={
            "steps": {"dataPoints": []},
            "heart-rate": {"dataPoints": [_heart_rate_point()]},
            "sleep": {"dataPoints": [_sleep_point()]},
        }
    )

    report = probe_google_health_day(_grant(), date(2026, 10, 1), transport=transport)
    by_stream = {stream.data_type: stream for stream in report.streams}

    assert by_stream["steps"].schema_status == "endpoint_accessible_empty"
    assert by_stream["steps"].record_count == 0
    assert by_stream["heart-rate"].schema_status == "schema_observed_compatible"
    assert by_stream["sleep"].schema_status == "schema_observed_compatible"
    assert report.exit_status == 2


def test_probe_marks_an_incompatible_record_without_claiming_complete_verification() -> None:
    transport, _ = _health_transport(
        points={
            "steps": {"dataPoints": [_steps_point()]},
            "heart-rate": {"dataPoints": [_heart_rate_point()]},
            "sleep": {"dataPoints": [_sleep_point(sleep_type="UNKNOWN")]},
        }
    )

    report = probe_google_health_day(_grant(), date(2026, 10, 1), transport=transport)
    by_stream = {stream.data_type: stream for stream in report.streams}

    assert by_stream["sleep"].schema_status == "unsupported_or_incomplete"
    assert by_stream["sleep"].record_count == 1
    assert report.exit_status == 2


def test_probe_reports_full_observed_schema_success_without_health_values() -> None:
    transport, _ = _health_transport(
        points={
            "steps": {"dataPoints": [_steps_point()]},
            "heart-rate": {"dataPoints": [_heart_rate_point()]},
            "sleep": {"dataPoints": [_sleep_point()]},
        }
    )

    report = probe_google_health_day(_grant(), date(2026, 10, 1), transport=transport)
    rendered = render_probe_report(report)

    assert report.exit_status == 0
    assert ACCESS_TOKEN not in rendered
    assert HEALTH_USER_ID not in rendered
    assert "beatsPerMinute" not in rendered
    assert 'count": "1' not in rendered


def test_probe_stops_before_streams_for_an_unlinked_or_invalid_identity() -> None:
    unlinked_transport, unlinked_requests = _health_transport(
        identity={
            "error": {
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                        "reason": "ACCOUNT_NOT_LINKED",
                    }
                ]
            }
        },
        identity_status=400,
    )
    unlinked = probe_google_health_day(_grant(), date(2026, 10, 1), transport=unlinked_transport)
    assert unlinked.identity_status == "account_not_linked"
    assert len(unlinked_requests) == 1
    assert unlinked.exit_status == 1

    invalid_transport, invalid_requests = _health_transport(identity={"healthUserId": "not safe!"})
    invalid = probe_google_health_day(_grant(), date(2026, 10, 1), transport=invalid_transport)
    assert invalid.identity_status == "identity_invalid"
    assert len(invalid_requests) == 1
    assert invalid.exit_status == 1


def test_probe_does_not_echo_google_error_payloads_or_account_identifiers() -> None:
    private_error = "private-google-error-sentinel"
    transport, _ = _health_transport(
        identity={"error": {"message": private_error, "healthUserId": HEALTH_USER_ID}},
        identity_status=403,
    )

    report = probe_google_health_day(_grant(), date(2026, 10, 1), transport=transport)
    rendered = render_probe_report(report)

    assert report.identity_status == "api_access_denied"
    assert report.exit_status == 1
    assert private_error not in rendered
    assert HEALTH_USER_ID not in rendered


def test_probe_uses_the_fixed_health_api_base_url() -> None:
    transport, requests = _health_transport(
        points={
            "steps": {"dataPoints": [_steps_point()]},
            "heart-rate": {"dataPoints": [_heart_rate_point()]},
            "sleep": {"dataPoints": [_sleep_point()]},
        }
    )

    probe_google_health_day(_grant(), date(2026, 10, 1), transport=transport)

    assert all(str(request.url).startswith(GOOGLE_HEALTH_API_BASE_URL) for request in requests)


def test_probe_suppresses_reconciled_page_token_logging_and_restores_httpx_logging(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger = logging.getLogger("httpx")
    original_level = logger.level
    logger.setLevel(logging.DEBUG)
    steps_pages = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal steps_pages
        if request.url.path == "/v4/users/me/identity":
            return httpx.Response(200, json={"healthUserId": HEALTH_USER_ID})
        if request.url.path.endswith("/dataTypes/steps/dataPoints:reconcile"):
            steps_pages += 1
            if steps_pages == 1:
                return httpx.Response(
                    200,
                    json={"dataPoints": [_steps_point()], "nextPageToken": PAGE_TOKEN},
                )
            return httpx.Response(200, json={"dataPoints": []})
        if request.url.path.endswith("/dataTypes/heart-rate/dataPoints:reconcile"):
            return httpx.Response(200, json={"dataPoints": [_heart_rate_point()]})
        if request.url.path.endswith("/dataTypes/sleep/dataPoints:reconcile"):
            return httpx.Response(200, json={"dataPoints": [_sleep_point()]})
        return httpx.Response(404)

    try:
        with caplog.at_level(logging.DEBUG):
            report = probe_google_health_day(
                _grant(),
                date(2026, 10, 1),
                transport=httpx.MockTransport(handler),
            )
        assert logger.level == logging.DEBUG
    finally:
        logger.setLevel(original_level)

    assert report.exit_status == 0
    assert PAGE_TOKEN not in caplog.text
