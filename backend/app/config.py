"""Configuration with explicit development, test, and production guardrails."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEMO_CONSENT_DOCUMENT_VERSION = "demo-nonproduction-v1"
DEMO_CONSENT_NOTICE = (
    "Synthetic demonstration only; not institutional consent or evidence of study approval."
)


class Settings(BaseSettings):
    """Runtime settings loaded only when an application or CLI is created."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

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
