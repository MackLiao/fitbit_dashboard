"""Private Google OAuth transport. Secrets never enter API response models or logs."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import httpx
import requests
from cryptography.fernet import Fernet
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow

from app.config import Settings
from app.google_probe import (
    _HEALTH_USER_ID,
    GOOGLE_AUTHORIZATION_ENDPOINT,
    GOOGLE_HEALTH_API_BASE_URL,
    GOOGLE_HEALTH_SCOPES,
    GOOGLE_TOKEN_ENDPOINT,
    BoundedTokenAdapter,
    _read_bounded_httpx_response,
    _suppress_sensitive_transport_logging,
    exchange_google_authorization_code,
)
from app.providers import ProviderTransientError

SCOPE_BY_METRIC = dict(zip(("steps", "heart_rate", "sleep"), GOOGLE_HEALTH_SCOPES, strict=True))


class GoogleConnectionError(ValueError):
    """A deliberately non-sensitive authorization failure."""


def encrypt_secret(settings: Settings, binding: str, value: str) -> str:
    key = settings.google_token_encryption_key
    if not key:
        raise GoogleConnectionError("Google encryption is unavailable.")
    return (
        Fernet(key.get_secret_value().encode())
        .encrypt(json.dumps([binding, value]).encode())
        .decode()
    )


def decrypt_secret(settings: Settings, binding: str, ciphertext: str) -> str:
    try:
        key = settings.google_token_encryption_key
        decoded = json.loads(Fernet(key.get_secret_value().encode()).decrypt(ciphertext.encode()))
        if len(decoded) != 2 or decoded[0] != binding or not isinstance(decoded[1], str):
            raise ValueError
        return decoded[1]
    except Exception:
        raise GoogleConnectionError(
            "Google credentials are unavailable. Reconnect the source."
        ) from None


def oauth_flow(settings: Settings, *, state: str, verifier: str) -> Flow:
    with _suppress_sensitive_transport_logging():
        flow = Flow.from_client_config(
            {
                "web": {
                    "client_id": settings.google_oauth_client_id,
                    "client_secret": settings.google_oauth_client_secret.get_secret_value(),
                    "auth_uri": GOOGLE_AUTHORIZATION_ENDPOINT,
                    "token_uri": GOOGLE_TOKEN_ENDPOINT,
                    "redirect_uris": [settings.google_oauth_redirect_uri],
                }
            },
            scopes=list(GOOGLE_HEALTH_SCOPES),
            redirect_uri=settings.google_oauth_redirect_uri,
            state=state,
            code_verifier=verifier,
            autogenerate_code_verifier=False,
        )
        flow.oauth2session.trust_env = False
        return flow


@dataclass(frozen=True, repr=False)
class VerifiedGrant:
    refresh_token: str
    scopes: frozenset[str]
    identity_hash: str


def exchange_and_identify(
    settings: Settings,
    *,
    state: str,
    verifier: str,
    code: str,
    token_transport=None,
    api_transport=None,
) -> VerifiedGrant:
    flow = oauth_flow(settings, state=state, verifier=verifier)
    try:
        with _suppress_sensitive_transport_logging():
            grant = exchange_google_authorization_code(flow, code, transport=token_transport)
            refresh = flow.oauth2session.token.get("refresh_token")
            if not grant.granted_scopes or not isinstance(refresh, str) or not refresh:
                raise GoogleConnectionError(
                    "Google did not grant background access. "
                    "Reconnect and allow at least one measurement."
                )
            with httpx.Client(
                transport=api_transport,
                headers={"Authorization": f"Bearer {grant.access_token}"},
                timeout=20,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                with client.stream(
                    "GET", f"{GOOGLE_HEALTH_API_BASE_URL}/users/me/identity"
                ) as response:
                    body = _read_bounded_httpx_response(response, 65536)
                    if response.status_code != 200:
                        raise GoogleConnectionError(
                            "This Google account could not be linked to Fitbit data."
                        )
                payload = json.loads(body)
                identity = payload.get("healthUserId") if isinstance(payload, dict) else None
                if not isinstance(identity, str) or not _HEALTH_USER_ID.fullmatch(identity):
                    raise GoogleConnectionError("Google returned an invalid health identity.")
            return VerifiedGrant(
                refresh,
                grant.granted_scopes,
                hashlib.sha256(f"google-health:{identity}".encode()).hexdigest(),
            )
    except GoogleConnectionError:
        raise
    except Exception:
        raise GoogleConnectionError(
            "Google authorization failed. Start a new connection."
        ) from None
    finally:
        flow.oauth2session.close()


def refresh_access(
    settings: Settings, refresh_token: str, *, token_transport=None
) -> tuple[str, str]:
    """Refresh through the official library and a bounded, fixed-endpoint transport."""
    credentials = Credentials(
        None,
        refresh_token=refresh_token,
        token_uri=GOOGLE_TOKEN_ENDPOINT,
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret.get_secret_value(),
    )
    with requests.Session() as session:
        session.trust_env = False
        adapter = BoundedTokenAdapter(timeout_seconds=20, transport=token_transport)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        try:
            with _suppress_sensitive_transport_logging():
                credentials.refresh(GoogleRequest(session=session))
            if not credentials.token or not credentials.refresh_token:
                raise ValueError
            return credentials.token, credentials.refresh_token
        except Exception:
            if (
                adapter.last_status is None
                or adapter.last_status == 429
                or adapter.last_status >= 500
            ):
                raise ProviderTransientError(
                    "Google token service is temporarily unavailable."
                ) from None
            raise GoogleConnectionError("Google access needs reconnection.") from None


def revoke_refresh_token(refresh_token: str) -> None:
    """Best effort remote revocation; the local grant has already been removed."""
    try:
        with (
            _suppress_sensitive_transport_logging(),
            httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client,
        ):
            with client.stream(
                "POST", "https://oauth2.googleapis.com/revoke", data={"token": refresh_token}
            ) as response:
                _read_bounded_httpx_response(response, 16384)
    except Exception:
        # Local disconnect is immediate even when Google is unreachable. Patients
        # can also revoke access in their Google account permissions.
        pass
