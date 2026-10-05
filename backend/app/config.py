"""Configuration with explicit development, test, and production guardrails."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEMO_CONSENT_DOCUMENT_VERSION = "demo-nonproduction-v1"
DEMO_CONSENT_NOTICE = (
    "Synthetic demonstration only; not institutional consent or evidence of study approval."
)


class Settings(BaseSettings):
    """Runtime settings loaded only when an application or CLI is created."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Configuration errors are routinely rendered into service-manager logs.
        # A DATABASE_URL may contain a password, so Pydantic must not echo inputs.
        hide_input_in_errors=True,
    )

    app_name: str = "Fieldwork"
    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://fieldwork@127.0.0.1:5432/fieldwork"
    allowed_origins: list[str] = Field(default_factory=lambda: ["http://127.0.0.1:5173"])
    public_web_origin: str = "http://127.0.0.1:5173"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    session_cookie_name: str = "fieldwork_session"
    session_lifetime_minutes: int = Field(default=720, ge=5, le=43_200)
    cookie_secure: bool | None = None
    demo_mode: bool = False
    private_storage_root: Path = Path(".local/private-data")
    upload_max_bytes: int = Field(
        default=16 * 1024 * 1024,
        ge=1_024,
        le=16 * 1024 * 1024,
    )
    mock_sync_interval_minutes: int = Field(default=1_440, ge=5, le=43_200)
    google_health_enabled: bool = False
    google_health_base_url: str = "https://health.googleapis.com/v4"
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    google_oauth_redirect_uri: str | None = None

    google_token_encryption_key: SecretStr | None = None
    google_sync_interval_minutes: int = Field(default=30, ge=5, le=1440)
    google_history_days: int = Field(default=1095, ge=1, le=1096)

    @model_validator(mode="after")
    def validate_security(self) -> Settings:
        if self.cookie_secure is None:
            self.cookie_secure = self.app_env == "production"

        if not self.allowed_origins or "*" in self.allowed_origins:
            raise ValueError(
                "allowed_origins must contain explicit origins and cannot contain '*'."
            )
        if self.public_web_origin not in self.allowed_origins:
            raise ValueError("public_web_origin must be one of allowed_origins.")

        if self.google_health_enabled:
            if self.demo_mode:
                raise ValueError("Real Google collection cannot run in demo mode.")
            if not all(
                (
                    self.google_oauth_client_id,
                    self.google_oauth_client_secret,
                    self.google_oauth_redirect_uri,
                    self.google_token_encryption_key,
                )
            ):
                raise ValueError(
                    "Google collection requires OAuth configuration and an encryption key."
                )
            try:
                Fernet(self.google_token_encryption_key.get_secret_value().encode())
                callback = urlsplit(self.google_oauth_redirect_uri)
                if (
                    not callback.hostname
                    or callback.query
                    or callback.fragment
                    or callback.username
                    or callback.password
                ):
                    raise ValueError
                if callback.path != "/api/patient/sources/google/callback":
                    raise ValueError
                if callback.scheme != "https" and not (
                    self.app_env != "production"
                    and callback.scheme == "http"
                    and callback.hostname in {"127.0.0.1", "localhost"}
                ):
                    raise ValueError
                if self.google_health_base_url != "https://health.googleapis.com/v4":
                    raise ValueError
            except Exception:
                raise ValueError(
                    "Google callback or encryption configuration is invalid."
                ) from None

        if self.app_env == "production":
            if self.demo_mode:
                raise ValueError("demo_mode must be disabled in production.")
            if not self.cookie_secure:
                raise ValueError("production session cookies must set Secure.")
            if any(not origin.startswith("https://") for origin in self.allowed_origins):
                raise ValueError("production allowed_origins must use HTTPS.")
            if self.database_url == "postgresql+psycopg://fieldwork@127.0.0.1:5432/fieldwork":
                raise ValueError("production requires an explicit DATABASE_URL.")
        return self


@lru_cache
def get_settings() -> Settings:
    """Build settings without opening a database connection."""

    return Settings()
