"""One-day, read-only Google Health OAuth and schema diagnostic.

This module is deliberately separate from the Fieldwork application runtime. It
loads only three explicit environment values, keeps OAuth tokens in memory, and
reports only endpoint/schema status plus record counts. It never opens Settings,
the database, the worker, or the demo consent flow.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import secrets
import selectors
import socket
import threading
import time
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from urllib.parse import parse_qsl, urlsplit

import httpx
import requests
from google_auth_oauthlib.flow import Flow
from requests.adapters import BaseAdapter
from requests.structures import CaseInsensitiveDict

from app.providers import (
    GoogleHealthV4Adapter,
    ProviderProtocolError,
    ProviderTransientError,
    build_google_health_filter,
    map_google_heart_rate,
    map_google_sleep,
    map_google_steps,
)

GOOGLE_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_HEALTH_API_BASE_URL = "https://health.googleapis.com/v4"
GOOGLE_HEALTH_SCOPES = (
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
)
DEFAULT_LOOPBACK_REDIRECT_URI = "http://127.0.0.1:8765/oauth/callback"

_CALLBACK_HOST = "127.0.0.1"
_CALLBACK_PORT = 8765
_CALLBACK_PATH = "/oauth/callback"
_CALLBACK_REQUEST_MAX_BYTES = 8 * 1024
_TOKEN_RESPONSE_MAX_BYTES = 64 * 1024
_IDENTITY_RESPONSE_MAX_BYTES = 64 * 1024
_NETWORK_TIMEOUT_SECONDS = 15.0
_CALLBACK_TIMEOUT_SECONDS = 300.0
_HEALTH_USER_ID = re.compile(r"^[A-Za-z0-9-]{1,63}$")
_SCOPE_BY_DATA_TYPE = {
    "steps": GOOGLE_HEALTH_SCOPES[0],
    "heart-rate": GOOGLE_HEALTH_SCOPES[1],
    "sleep": GOOGLE_HEALTH_SCOPES[2],
}
_MAPPER_BY_DATA_TYPE = {
    "steps": map_google_steps,
    "heart-rate": map_google_heart_rate,
    "sleep": map_google_sleep,
}
_SOURCE_ORIGIN = "google-health-probe"


class GoogleProbeError(RuntimeError):
    """A controlled, token-free diagnostic failure."""

    public_code = "diagnostic_failed"


class GoogleProbeConfigurationError(GoogleProbeError):
    """The operator has not supplied a safe local diagnostic configuration."""

    public_code = "configuration_invalid"


class GoogleProbeCallbackError(GoogleProbeError):
    """The local OAuth callback was malformed, expired, or unsafe."""

    public_code = "callback_invalid"


class GoogleProbeCancelled(GoogleProbeError):
    """The account holder cancelled the browser authorization."""

    public_code = "authorization_cancelled"


class GoogleProbeAuthorizationError(GoogleProbeError):
    """The token exchange failed without exposing OAuth material."""

    public_code = "authorization_failed"


@dataclass(frozen=True)
class GoogleProbeCredentials:
    """The three local values needed for the isolated OAuth flow."""

    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str


@dataclass(frozen=True)
class OAuthGrant:
    """Validated, memory-only OAuth material for this one diagnostic run."""

    access_token: str = field(repr=False)
    expires_at: float
    granted_scopes: frozenset[str] | None


@dataclass(frozen=True)
class StreamProbeResult:
    """Safe per-stream outcome without values, identifiers, or response detail."""

    data_type: str
    access_status: Literal[
        "granted", "not_granted", "unverified", "api_access_denied", "not_checked"
    ]
    schema_status: Literal[
        "not_checked",
        "endpoint_accessible_empty",
        "schema_observed_compatible",
        "unsupported_or_incomplete",
        "api_unavailable",
    ]
    record_count: int | None


@dataclass(frozen=True)
class GoogleHealthProbeReport:
    """Serializable result for the standalone command's safe output."""

    day_utc: date
    identity_status: Literal[
        "linked",
        "not_attempted",
        "account_not_linked",
        "identity_invalid",
        "api_access_denied",
        "api_unavailable",
        "api_error",
    ]
    streams: tuple[StreamProbeResult, ...]
    exit_status: int

    def public_dict(self) -> dict[str, object]:
        result = (
            "complete"
            if self.exit_status == 0
            else "partial"
            if self.exit_status == 2
            else "failed"
        )
        return {
            "date_utc": self.day_utc.isoformat(),
            "identity_status": self.identity_status,
            "result": result,
            "exit_status": self.exit_status,
            "streams": [
                {
                    "data_type": stream.data_type,
                    "access_status": stream.access_status,
                    "schema_status": stream.schema_status,
                    "record_count": stream.record_count,
                }
                for stream in self.streams
            ],
        }


@dataclass
class _ScopeCapture:
    present: bool = False
    raw_value: object = None


def load_google_probe_credentials(
    environ: Mapping[str, str] | None = None,
) -> GoogleProbeCredentials:
    """Read only the three documented OAuth values, without loading ``.env``."""

    values = os.environ if environ is None else environ
    names = (
        "GOOGLE_OAUTH_CLIENT_ID",
        "GOOGLE_OAUTH_CLIENT_SECRET",
        "GOOGLE_OAUTH_REDIRECT_URI",
    )
    loaded: dict[str, str] = {}
    for name in names:
        value = values.get(name)
        if type(value) is not str or not value.strip():
            raise GoogleProbeConfigurationError(
                "Google OAuth diagnostic credentials are incomplete."
            )
        loaded[name] = value
    if loaded["GOOGLE_OAUTH_REDIRECT_URI"] != DEFAULT_LOOPBACK_REDIRECT_URI:
        raise GoogleProbeConfigurationError(
            "Google OAuth diagnostic redirect is not the fixed loopback URI."
        )
    return GoogleProbeCredentials(
        client_id=loaded["GOOGLE_OAUTH_CLIENT_ID"],
        client_secret=loaded["GOOGLE_OAUTH_CLIENT_SECRET"],
        redirect_uri=loaded["GOOGLE_OAUTH_REDIRECT_URI"],
    )


def build_google_oauth_flow(
    credentials: GoogleProbeCredentials,
    *,
    state: str | None = None,
    code_verifier: str | None = None,
) -> Flow:
    """Build the official Google OAuth flow from fixed trusted configuration."""

    if credentials.redirect_uri != DEFAULT_LOOPBACK_REDIRECT_URI:
        raise GoogleProbeConfigurationError(
            "Google OAuth diagnostic redirect is not the fixed loopback URI."
        )
    state_value = state if state is not None else secrets.token_urlsafe(32)
    verifier = code_verifier if code_verifier is not None else secrets.token_urlsafe(64)
    if type(state_value) is not str or not state_value:
        raise GoogleProbeConfigurationError("Google OAuth diagnostic state is invalid.")
    if type(verifier) is not str or not 43 <= len(verifier) <= 128:
        raise GoogleProbeConfigurationError("Google OAuth diagnostic PKCE verifier is invalid.")
    client_config = {
        "web": {
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
            "auth_uri": GOOGLE_AUTHORIZATION_ENDPOINT,
            "token_uri": GOOGLE_TOKEN_ENDPOINT,
            "redirect_uris": [DEFAULT_LOOPBACK_REDIRECT_URI],
        }
    }
    flow = Flow.from_client_config(
        client_config,
        scopes=list(GOOGLE_HEALTH_SCOPES),
        redirect_uri=DEFAULT_LOOPBACK_REDIRECT_URI,
        state=state_value,
        code_verifier=verifier,
        autogenerate_code_verifier=False,
    )
    flow.oauth2session.trust_env = False
    return flow


class BoundedTokenAdapter(BaseAdapter):
    """A requests adapter that permits one bounded HTTPS token endpoint exchange."""

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = _NETWORK_TIMEOUT_SECONDS,
    ) -> None:
        self.last_status: int | None = None
        self._timeout_seconds = _positive_timeout(timeout_seconds)
        self._client = httpx.Client(
            transport=transport,
            timeout=self._timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        )

    def send(self, request: requests.PreparedRequest, **kwargs: Any) -> requests.Response:
        if request.method != "POST" or request.url != GOOGLE_TOKEN_ENDPOINT:
            raise requests.ConnectionError("Google token endpoint request was refused.")
        if kwargs.get("verify") is False:
            raise requests.ConnectionError("Google token endpoint TLS validation was refused.")
        timeout = min(
            self._timeout_seconds, _positive_timeout(kwargs.get("timeout", self._timeout_seconds))
        )
        body = _request_body_bytes(request.body)
        try:
            with self._client.stream(
                "POST",
                GOOGLE_TOKEN_ENDPOINT,
                content=body,
                headers=dict(request.headers),
                timeout=timeout,
                follow_redirects=False,
            ) as upstream:
                self.last_status = upstream.status_code
                if upstream.status_code != 200:
                    raise requests.ConnectionError("Google token endpoint response was refused.")
                content = _read_bounded_httpx_response(upstream, _TOKEN_RESPONSE_MAX_BYTES)
                response = requests.Response()
                response.status_code = upstream.status_code
                response.headers = CaseInsensitiveDict(upstream.headers)
                response.url = request.url
                response.request = request
                response.reason = "Google token endpoint response"
                response.encoding = "utf-8"
                response._content = content  # noqa: SLF001 - requests requires buffered response content.
                return response
        except requests.RequestException:
            raise
        except httpx.HTTPError:
            raise requests.ConnectionError(
                "Google token exchange request could not be completed."
            ) from None

    def close(self) -> None:
        self._client.close()


def exchange_google_authorization_code(
    flow: Flow,
    code: str,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout_seconds: float = _NETWORK_TIMEOUT_SECONDS,
    now: Callable[[], float] = time.time,
) -> OAuthGrant:
    """Exchange one locally validated code through the official OAuth client library."""

    if type(code) is not str or not code:
        raise GoogleProbeAuthorizationError("Google authorization code was not accepted.")
    timeout = _positive_timeout(timeout_seconds)
    session = flow.oauth2session
    session.trust_env = False
    adapter = BoundedTokenAdapter(transport=transport, timeout_seconds=timeout)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    scope_capture = _ScopeCapture()
    session.register_compliance_hook("access_token_response", _capture_scope(scope_capture))
    try:
        with _suppress_sensitive_transport_logging():
            try:
                token = flow.fetch_token(code=code, timeout=timeout)
            except Warning as warning:
                token = _scope_warning_token(warning)
                if token is None:
                    raise GoogleProbeAuthorizationError(
                        "Google authorization token exchange failed."
                    ) from None
                session.token = token
        validated = _validated_token(token, now=now)
        try:
            library_credentials = flow.credentials
        except Exception:
            raise GoogleProbeAuthorizationError(
                "Google authorization token exchange failed."
            ) from None
        if library_credentials.token != validated["access_token"]:
            raise GoogleProbeAuthorizationError("Google authorization token exchange failed.")
        return OAuthGrant(
            access_token=validated["access_token"],
            expires_at=validated["expires_at"],
            granted_scopes=_captured_granted_scopes(scope_capture),
        )
    except GoogleProbeAuthorizationError:
        raise
    except Exception:
        raise GoogleProbeAuthorizationError("Google authorization token exchange failed.") from None
    finally:
        adapter.close()


def authorize_google_health(
    credentials: GoogleProbeCredentials,
    *,
    browser_opener: Callable[[str], bool | None] = webbrowser.open,
    callback_timeout_seconds: float = _CALLBACK_TIMEOUT_SECONDS,
    token_transport: httpx.BaseTransport | None = None,
) -> OAuthGrant:
    """Open the system browser, validate one local callback, then exchange one code."""

    with _suppress_sensitive_transport_logging():
        state = secrets.token_urlsafe(32)
        flow = build_google_oauth_flow(credentials, state=state)
        authorization_url, returned_state = flow.authorization_url(
            access_type="online",
            include_granted_scopes="false",
        )
        if returned_state != state:
            raise GoogleProbeAuthorizationError("Google authorization could not be started.")
        with LoopbackCallbackServer(
            expected_state=state,
            timeout_seconds=callback_timeout_seconds,
        ) as listener:
            try:
                opened = browser_opener(authorization_url)
            except Exception:
                raise GoogleProbeAuthorizationError(
                    "Google authorization could not be started."
                ) from None
            if opened is False:
                raise GoogleProbeAuthorizationError("Google authorization could not be started.")
            code = listener.wait_for_callback()
        return exchange_google_authorization_code(flow, code, transport=token_transport)


class LoopbackCallbackServer:
    """A single-use, absolute-deadline listener for the fixed local callback."""

    def __init__(
        self,
        *,
        expected_state: str,
        timeout_seconds: float,
        port: int = _CALLBACK_PORT,
        monotonic: Callable[[], float] = time.monotonic,
        started_monotonic: float | None = None,
    ) -> None:
        if type(expected_state) is not str or not expected_state:
            raise GoogleProbeCallbackError("Google authorization callback state is invalid.")
        if type(port) is not int or not 0 <= port <= 65_535:
            raise GoogleProbeCallbackError("Google authorization callback port is invalid.")
        self._expected_state = expected_state
        self._port = port
        self._monotonic = monotonic
        started = monotonic() if started_monotonic is None else started_monotonic
        self._deadline = started + _positive_timeout(timeout_seconds)
        self._socket: socket.socket | None = None
        self._consumed = False
        self._closed = False

    @property
    def port(self) -> int:
        return self._port

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self) -> LoopbackCallbackServer:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind((_CALLBACK_HOST, self._port))
            listener.listen(1)
            listener.setblocking(False)
            self._port = int(listener.getsockname()[1])
        except OSError:
            listener.close()
            raise GoogleProbeCallbackError(
                "Google authorization callback could not start."
            ) from None
        self._socket = listener
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def wait_for_callback(self, *, cancel: Callable[[], bool] | None = None) -> str:
        """Accept exactly one state-bound authorization code before one deadline."""

        if self._consumed:
            raise GoogleProbeCallbackError("Google authorization callback was already used.")
        if self._socket is None or self._closed:
            raise GoogleProbeCallbackError("Google authorization callback is unavailable.")
        listener = self._socket
        with selectors.DefaultSelector() as selector:
            selector.register(listener, selectors.EVENT_READ)
            while True:
                if cancel is not None and cancel():
                    self.close()
                    raise GoogleProbeCancelled("Google authorization was cancelled.")
                remaining = self._remaining_time()
                if remaining <= 0:
                    self.close()
                    raise GoogleProbeCallbackError("Google authorization callback expired.")
                events = selector.select(timeout=min(remaining, 0.1))
                if not events:
                    continue
                try:
                    connection, _address = listener.accept()
                except OSError:
                    self.close()
                    raise GoogleProbeCallbackError(
                        "Google authorization callback is unavailable."
                    ) from None
                with connection:
                    connection.setblocking(False)
                    try:
                        code = self._validate_request(connection, cancel=cancel)
                    except GoogleProbeCancelled:
                        self._write_browser_response(connection, accepted=False)
                        self.close()
                        raise
                    except GoogleProbeCallbackError:
                        self._write_browser_response(connection, accepted=False)
                        if self._remaining_time() <= 0:
                            self.close()
                            raise GoogleProbeCallbackError(
                                "Google authorization callback expired."
                            ) from None
                        continue
                    self._write_browser_response(connection, accepted=True)
                    self._consumed = True
                    self.close()
                    return code

    def _remaining_time(self) -> float:
        return self._deadline - self._monotonic()

    def _validate_request(
        self, connection: socket.socket, *, cancel: Callable[[], bool] | None = None
    ) -> str:
        request = self._read_request_headers(connection, cancel=cancel)
        try:
            head = request.decode("ascii")
        except UnicodeDecodeError:
            raise GoogleProbeCallbackError("Google authorization callback is invalid.") from None
        lines = head.split("\r\n")
        if not lines or len(lines[0].split(" ")) != 3:
            raise GoogleProbeCallbackError("Google authorization callback is invalid.")
        method, target, version = lines[0].split(" ")
        if method != "GET" or version != "HTTP/1.1":
            raise GoogleProbeCallbackError("Google authorization callback is invalid.")
        host_values = [line[5:].strip() for line in lines[1:] if line.lower().startswith("host:")]
        if host_values != [f"{_CALLBACK_HOST}:{self._port}"]:
            raise GoogleProbeCallbackError("Google authorization callback host is invalid.")
        try:
            parsed = urlsplit(target)
        except ValueError:
            raise GoogleProbeCallbackError("Google authorization callback is invalid.") from None
        if parsed.scheme or parsed.netloc or parsed.path != _CALLBACK_PATH or parsed.fragment:
            raise GoogleProbeCallbackError("Google authorization callback path is invalid.")
        try:
            query = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
        except ValueError:
            raise GoogleProbeCallbackError("Google authorization callback is invalid.") from None
        values: dict[str, list[str]] = {}
        for name, value in query:
            values.setdefault(name, []).append(value)
        if len(values.get("state", [])) != 1 or values["state"][0] != self._expected_state:
            raise GoogleProbeCallbackError("Google authorization callback state is invalid.")
        if "error" in values:
            if len(values["error"]) != 1:
                raise GoogleProbeCallbackError("Google authorization callback is invalid.")
            raise GoogleProbeCancelled("Google authorization was cancelled.")
        if len(values.get("code", [])) != 1 or not values["code"][0]:
            raise GoogleProbeCallbackError("Google authorization callback code is invalid.")
        return values["code"][0]

    def _read_request_headers(
        self, connection: socket.socket, *, cancel: Callable[[], bool] | None = None
    ) -> bytes:
        data = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(connection, selectors.EVENT_READ)
            while b"\r\n\r\n" not in data:
                if cancel is not None and cancel():
                    raise GoogleProbeCancelled("Google authorization was cancelled.")
                remaining = self._remaining_time()
                if remaining <= 0:
                    raise GoogleProbeCallbackError("Google authorization callback expired.")
                if not selector.select(timeout=min(remaining, 0.1)):
                    continue
                try:
                    chunk = connection.recv(1024)
                except BlockingIOError:
                    continue
                except OSError:
                    raise GoogleProbeCallbackError(
                        "Google authorization callback is invalid."
                    ) from None
                if not chunk:
                    raise GoogleProbeCallbackError("Google authorization callback is invalid.")
                if len(data) + len(chunk) > _CALLBACK_REQUEST_MAX_BYTES:
                    raise GoogleProbeCallbackError("Google authorization callback is too large.")
                data.extend(chunk)
        return bytes(data.split(b"\r\n\r\n", maxsplit=1)[0])

    def _write_browser_response(self, connection: socket.socket, *, accepted: bool) -> None:
        status = "200 OK" if accepted else "400 Bad Request"
        body = (
            b"Authorization complete. You can return to the terminal."
            if accepted
            else b"Authorization callback was not accepted. Use the latest sign-in link."
        )
        response = (
            f"HTTP/1.1 {status}\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "Cache-Control: no-store\r\n"
            "Pragma: no-cache\r\n"
            "Referrer-Policy: no-referrer\r\n"
            "Content-Security-Policy: default-src 'none'\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii") + body
        sent = 0
        with selectors.DefaultSelector() as selector:
            selector.register(connection, selectors.EVENT_WRITE)
            while sent < len(response):
                remaining = self._remaining_time()
                if remaining <= 0 or not selector.select(timeout=remaining):
                    return
                try:
                    written = connection.send(response[sent:])
                except (BlockingIOError, OSError):
                    return
                if written <= 0:
                    return
                sent += written


def utc_day_window(selected_day: date) -> tuple[datetime, datetime]:
    """Return the selected UTC calendar day as an aware half-open interval."""

    if type(selected_day) is not date:
        raise GoogleProbeConfigurationError("Google Health diagnostic date is invalid.")
    start = datetime.combine(selected_day, datetime.min.time(), tzinfo=UTC)
    return start, start + timedelta(days=1)


def probe_google_health_day(
    grant: OAuthGrant,
    selected_day: date,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout_seconds: float = _NETWORK_TIMEOUT_SECONDS,
) -> GoogleHealthProbeReport:
    """Check identity and the three read-only reconciled streams for one UTC day."""

    start, end = utc_day_window(selected_day)
    granted = grant.granted_scopes
    if granted is None:
        streams = tuple(
            StreamProbeResult(
                data_type=data_type,
                access_status="unverified",
                schema_status="not_checked",
                record_count=None,
            )
            for data_type in _SCOPE_BY_DATA_TYPE
        )
        return GoogleHealthProbeReport(
            day_utc=selected_day,
            identity_status="not_attempted",
            streams=streams,
            exit_status=2,
        )
    if not any(scope in granted for scope in _SCOPE_BY_DATA_TYPE.values()):
        streams = tuple(
            StreamProbeResult(
                data_type=data_type,
                access_status="not_granted",
                schema_status="not_checked",
                record_count=None,
            )
            for data_type in _SCOPE_BY_DATA_TYPE
        )
        return GoogleHealthProbeReport(
            day_utc=selected_day,
            identity_status="not_attempted",
            streams=streams,
            exit_status=2,
        )
    timeout = _positive_timeout(timeout_seconds)
    last_status: list[int] = []

    def remember_status(response: httpx.Response) -> None:
        last_status.append(response.status_code)

    headers = {"Authorization": f"Bearer {grant.access_token}", "Accept": "application/json"}
    with _suppress_sensitive_transport_logging():
        with httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            headers=headers,
            event_hooks={"response": [remember_status]},
        ) as client:
            identity_status = _probe_identity(client)
            if identity_status != "linked":
                streams = _not_checked_streams(granted)
                return GoogleHealthProbeReport(
                    day_utc=selected_day,
                    identity_status=identity_status,
                    streams=streams,
                    exit_status=1,
                )
            adapter = GoogleHealthV4Adapter(enabled=True, base_url=GOOGLE_HEALTH_API_BASE_URL)
            streams = tuple(
                _probe_stream(
                    client,
                    adapter,
                    data_type,
                    granted=granted,
                    start=start,
                    end=end,
                    last_status=last_status,
                )
                for data_type in _SCOPE_BY_DATA_TYPE
            )
    return GoogleHealthProbeReport(
        day_utc=selected_day,
        identity_status="linked",
        streams=streams,
        exit_status=_stream_exit_status(streams),
    )


def render_probe_report(report: GoogleHealthProbeReport) -> str:
    """Render only static status names and record counts for CLI output."""

    return json.dumps(report.public_dict(), sort_keys=True, separators=(",", ":"))


def diagnostic_main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    browser_opener: Callable[[str], bool | None] = webbrowser.open,
    output: Callable[[str], None] = print,
) -> int:
    """Run the standalone command without rendering secrets or browser callback values."""

    parser = argparse.ArgumentParser(
        description="Run a one-day, read-only Google Health schema diagnostic."
    )
    parser.add_argument(
        "--date",
        dest="date_value",
        metavar="YYYY-MM-DD",
        help="UTC day to inspect; defaults to the preceding UTC day.",
    )
    args = parser.parse_args(argv)
    try:
        selected_day = _selected_utc_day(args.date_value)
        credentials = load_google_probe_credentials(environ)
        grant = authorize_google_health(credentials, browser_opener=browser_opener)
        report = probe_google_health_day(grant, selected_day)
    except GoogleProbeError as error:
        output(json.dumps({"result": "failed", "reason": error.public_code}, sort_keys=True))
        return 1
    except Exception:
        output(json.dumps({"result": "failed", "reason": "diagnostic_failed"}, sort_keys=True))
        return 1
    output(render_probe_report(report))
    return report.exit_status


def _selected_utc_day(value: str | None) -> date:
    if value is None:
        return datetime.now(UTC).date() - timedelta(days=1)
    if type(value) is not str or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        raise GoogleProbeConfigurationError("Google Health diagnostic date is invalid.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise GoogleProbeConfigurationError("Google Health diagnostic date is invalid.") from None


def _probe_identity(
    client: httpx.Client,
) -> Literal[
    "linked",
    "account_not_linked",
    "identity_invalid",
    "api_access_denied",
    "api_unavailable",
    "api_error",
]:
    try:
        with client.stream(
            "GET",
            f"{GOOGLE_HEALTH_API_BASE_URL}/users/me/identity",
            follow_redirects=False,
        ) as response:
            body = _read_bounded_httpx_response(response, _IDENTITY_RESPONSE_MAX_BYTES)
    except httpx.HTTPError:
        return "api_unavailable"
    if response.status_code == 400 and _is_account_not_linked(body):
        return "account_not_linked"
    if response.status_code in {401, 403}:
        return "api_access_denied"
    if (
        response.status_code == 429
        or response.status_code >= 500
        or 300 <= response.status_code < 400
    ):
        return "api_unavailable"
    if response.status_code >= 400:
        return "api_error"
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        return "identity_invalid"
    health_user_id = payload.get("healthUserId") if type(payload) is dict else None
    if (
        type(health_user_id) is not str
        or not health_user_id.isascii()
        or not _HEALTH_USER_ID.fullmatch(health_user_id)
    ):
        return "identity_invalid"
    return "linked"


def _probe_stream(
    client: httpx.Client,
    adapter: GoogleHealthV4Adapter,
    data_type: str,
    *,
    granted: frozenset[str],
    start: datetime,
    end: datetime,
    last_status: list[int],
) -> StreamProbeResult:
    required_scope = _SCOPE_BY_DATA_TYPE[data_type]
    if required_scope not in granted:
        return StreamProbeResult(
            data_type=data_type,
            access_status="not_granted",
            schema_status="not_checked",
            record_count=None,
        )
    try:
        points = adapter.reconcile_data_points(
            client,
            data_type,
            filter_expression=build_google_health_filter(data_type, start, end),
        )
    except ProviderTransientError:
        return StreamProbeResult(
            data_type=data_type,
            access_status="granted",
            schema_status="api_unavailable",
            record_count=None,
        )
    except ProviderProtocolError:
        if last_status and last_status[-1] in {401, 403}:
            return StreamProbeResult(
                data_type=data_type,
                access_status="api_access_denied",
                schema_status="not_checked",
                record_count=None,
            )
        return StreamProbeResult(
            data_type=data_type,
            access_status="granted",
            schema_status="unsupported_or_incomplete",
            record_count=None,
        )
    mapper = _MAPPER_BY_DATA_TYPE[data_type]
    try:
        for point in points:
            mapper(point, source_origin=_SOURCE_ORIGIN)
    except ProviderProtocolError:
        return StreamProbeResult(
            data_type=data_type,
            access_status="granted",
            schema_status="unsupported_or_incomplete",
            record_count=len(points),
        )
    return StreamProbeResult(
        data_type=data_type,
        access_status="granted",
        schema_status="endpoint_accessible_empty" if not points else "schema_observed_compatible",
        record_count=len(points),
    )


def _not_checked_streams(granted: frozenset[str]) -> tuple[StreamProbeResult, ...]:
    return tuple(
        StreamProbeResult(
            data_type=data_type,
            access_status="granted" if scope in granted else "not_granted",
            schema_status="not_checked",
            record_count=None,
        )
        for data_type, scope in _SCOPE_BY_DATA_TYPE.items()
    )


def _stream_exit_status(streams: tuple[StreamProbeResult, ...]) -> int:
    if any(
        stream.access_status == "api_access_denied" or stream.schema_status == "api_unavailable"
        for stream in streams
    ):
        return 1
    if all(stream.schema_status == "schema_observed_compatible" for stream in streams):
        return 0
    return 2


def _is_account_not_linked(body: bytes) -> bool:
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        return False
    if type(payload) is not dict:
        return False
    error = payload.get("error")
    if type(error) is not dict:
        return False
    details = error.get("details")
    if type(details) is not list:
        return False
    return any(
        type(detail) is dict
        and detail.get("@type") == "type.googleapis.com/google.rpc.ErrorInfo"
        and detail.get("reason") == "ACCOUNT_NOT_LINKED"
        for detail in details
    )


def _capture_scope(capture: _ScopeCapture) -> Callable[[requests.Response], requests.Response]:
    def capture_scope(response: requests.Response) -> requests.Response:
        try:
            payload = json.loads(response.content)
        except (TypeError, ValueError):
            return response
        if type(payload) is dict and "scope" in payload:
            capture.present = True
            capture.raw_value = payload["scope"]
        return response

    return capture_scope


def _captured_granted_scopes(capture: _ScopeCapture) -> frozenset[str] | None:
    if not capture.present or type(capture.raw_value) is not str:
        return None
    raw_scope = capture.raw_value
    if not raw_scope.isascii() or any(
        character.isspace() and character != " " for character in raw_scope
    ):
        return None
    if raw_scope == "":
        return frozenset()
    return frozenset(set(raw_scope.split(" ")).intersection(GOOGLE_HEALTH_SCOPES))


def _scope_warning_token(warning: Warning) -> dict[str, Any] | None:
    if type(warning) is not Warning:
        return None
    token = getattr(warning, "token", None)
    old_scope = getattr(warning, "old_scope", None)
    new_scope = getattr(warning, "new_scope", None)
    if not isinstance(token, Mapping) or type(old_scope) is not list or type(new_scope) is not list:
        return None
    if set(old_scope) != set(GOOGLE_HEALTH_SCOPES) or not all(
        type(value) is str for value in new_scope
    ):
        return None
    return dict(token)


def _validated_token(token: Mapping[str, Any], *, now: Callable[[], float]) -> dict[str, Any]:
    access_token = token.get("access_token")
    token_type = token.get("token_type")
    expires_at = token.get("expires_at")
    if type(access_token) is not str or not access_token:
        raise GoogleProbeAuthorizationError("Google authorization token exchange failed.")
    if type(token_type) is not str or token_type.casefold() != "bearer":
        raise GoogleProbeAuthorizationError("Google authorization token exchange failed.")
    if type(expires_at) not in {int, float} or not math.isfinite(expires_at):
        raise GoogleProbeAuthorizationError("Google authorization token exchange failed.")
    expiry = float(expires_at)
    if expiry <= now() or expiry <= 0:
        raise GoogleProbeAuthorizationError("Google authorization token exchange failed.")
    return {"access_token": access_token, "expires_at": expiry}


def _read_bounded_httpx_response(response: httpx.Response, maximum_bytes: int) -> bytes:
    content_length = response.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > maximum_bytes:
                raise httpx.ReadError("response exceeded bound")
        except ValueError:
            raise httpx.ReadError("response had invalid content length") from None
    body = bytearray()
    for chunk in response.iter_bytes(chunk_size=8 * 1024):
        if len(body) + len(chunk) > maximum_bytes:
            raise httpx.ReadError("response exceeded bound")
        body.extend(chunk)
    return bytes(body)


def _positive_timeout(value: object) -> float:
    if type(value) not in {int, float} or isinstance(value, bool) or not math.isfinite(value):
        raise GoogleProbeAuthorizationError("Google network timeout is invalid.")
    timeout = float(value)
    if timeout <= 0:
        raise GoogleProbeAuthorizationError("Google network timeout is invalid.")
    return timeout


def _request_body_bytes(value: Any) -> bytes:
    if value is None:
        return b""
    if type(value) is bytes:
        return value
    if type(value) is str:
        return value.encode("utf-8")
    try:
        return bytes(value)
    except (TypeError, ValueError):
        raise requests.ConnectionError("Google token endpoint request was refused.") from None


_TRANSPORT_LOG_LOCK = threading.RLock()
_TRANSPORT_LOG_USERS = 0
_TRANSPORT_LOG_LEVELS: dict[logging.Logger, int] = {}


@contextmanager
def _suppress_sensitive_transport_logging() -> Any:
    # Reference counting keeps overlapping requests suppressed without holding a
    # process lock during network/database I/O (which could invert worker locks).
    global _TRANSPORT_LOG_USERS
    roots = (
        "google.auth",
        "google_auth_oauthlib",
        "oauthlib",
        "httpcore",
        "httpx",
        "requests",
        "requests_oauthlib",
        "urllib3",
    )
    with _TRANSPORT_LOG_LOCK:
        logger_names = set(roots)
        for name, logger in list(logging.Logger.manager.loggerDict.items()):
            if isinstance(logger, logging.Logger) and any(
                name == root or name.startswith(f"{root}.") for root in roots
            ):
                logger_names.add(name)
        for name in sorted(logger_names):
            logger = logging.getLogger(name)
            _TRANSPORT_LOG_LEVELS.setdefault(logger, logger.level)
            logger.setLevel(max(logging.WARNING, logger.level))
        _TRANSPORT_LOG_USERS += 1
    try:
        yield
    finally:
        with _TRANSPORT_LOG_LOCK:
            _TRANSPORT_LOG_USERS -= 1
            if _TRANSPORT_LOG_USERS == 0:
                for logger, level in _TRANSPORT_LOG_LEVELS.items():
                    logger.setLevel(level)
                _TRANSPORT_LOG_LEVELS.clear()
