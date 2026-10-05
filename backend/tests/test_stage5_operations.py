from __future__ import annotations

import io
import sys

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from app import cli
from app.config import Settings
from app.main import create_app


def _cli_settings() -> Settings:
    return Settings(
        app_env="test",
        database_url="postgresql+psycopg://fieldwork@127.0.0.1:5432/fitbit_test_stage5_cli",
        allowed_origins=["http://testserver"],
        public_web_origin="http://testserver",
        cookie_secure=False,
    )


def test_ready_requires_the_expected_schema_without_changing_liveness(app, client) -> None:
    assert client.get("/api/health").json() == {"status": "ok", "service": "fieldwork-api"}

    ready = client.get("/api/ready")
    assert ready.status_code == 200
    assert ready.json() == {
        "status": "ready",
        "service": "fieldwork-api",
        "schema_revision": "20261004_0009",
    }
    assert ready.headers["cache-control"] == "no-store"

    with app.state.engine.begin() as connection:
        connection.execute(
            text("INSERT INTO alembic_version (version_num) VALUES ('extra-branch')")
        )

    multi_head = client.get("/api/ready")
    assert multi_head.status_code == 503
    assert multi_head.json()["detail"] == "database schema is not ready"
    assert multi_head.headers["cache-control"] == "no-store"

    with app.state.engine.begin() as connection:
        connection.execute(text("DELETE FROM alembic_version WHERE version_num = 'extra-branch'"))
        connection.execute(text("UPDATE alembic_version SET version_num = 'not-the-expected-head'"))

    not_ready = client.get("/api/ready")
    assert not_ready.status_code == 503
    assert not_ready.json() == {
        "status": "not_ready",
        "service": "fieldwork-api",
        "detail": "database schema is not ready",
    }
    assert not_ready.headers["cache-control"] == "no-store"
    assert "postgres" not in not_ready.text.lower()
    assert "pytest_" not in not_ready.text


def test_ready_hides_connection_configuration_when_database_is_unavailable() -> None:
    unavailable = create_app(
        Settings(
            app_env="test",
            database_url="postgresql+psycopg://fieldwork@127.0.0.1:1/fitbit_test_not_running",
            allowed_origins=["http://testserver"],
            public_web_origin="http://testserver",
            cookie_secure=False,
        )
    )
    with TestClient(unavailable) as test_client:
        response = test_client.get("/api/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "service": "fieldwork-api",
        "detail": "database is unavailable",
    }
    assert "127.0.0.1" not in response.text
    assert "fitbit_test_not_running" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_bootstrap_admin_reads_a_password_from_stdin_and_rejects_argv_secrets(
    monkeypatch, capsys
) -> None:
    calls: list[tuple[Settings, str, str]] = []
    monkeypatch.setattr(cli, "get_settings", _cli_settings)
    monkeypatch.setattr(
        cli,
        "bootstrap_admin",
        lambda settings, *, email, password: calls.append((settings, email, password)),
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO("stdin-only-secret\n"))

    assert (
        cli.main(
            [
                "bootstrap-admin",
                "--email",
                "admin-stage5@example.test",
                "--password-stdin",
            ]
        )
        == 0
    )
    assert calls == [(_cli_settings(), "admin-stage5@example.test", "stdin-only-secret")]
    assert "stdin-only-secret" not in capsys.readouterr().out

    with pytest.raises(SystemExit):
        cli.main(
            [
                "bootstrap-admin",
                "--email",
                "admin-stage5@example.test",
                "--password",
                "must-not-be-supported",
            ]
        )

    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{'a' * 257}\n"))
    with pytest.raises(ValueError, match="256"):
        cli.main(
            [
                "bootstrap-admin",
                "--email",
                "admin-stage5@example.test",
                "--password-stdin",
            ]
        )


def test_settings_validation_never_echoes_database_passwords() -> None:
    sentinel = "stage5-only-password-sentinel"
    with pytest.raises(ValidationError) as raised:
        Settings(
            app_env="production",
            database_url=f"postgresql+psycopg://fieldwork:{sentinel}@db.example/fieldwork",
            allowed_origins=["http://fieldwork.example"],
            public_web_origin="http://fieldwork.example",
        )
    message = str(raised.value)
    assert "production allowed_origins must use HTTPS" in message
    assert sentinel not in message
    assert Settings.model_config["hide_input_in_errors"] is True
