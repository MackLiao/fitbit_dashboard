from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from app.config import Settings

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_SOURCE = REPOSITORY_ROOT / "scripts" / "google-health-credentials.py"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8765/oauth/callback"
CLIENT_ID = "credential-test.apps.googleusercontent.com"
CLIENT_SECRET = "credential-test-$dollar-`backtick`-'quote'-\\\"double\\\""
PUBLICATION_UNCERTAIN_MESSAGE = (
    "Credential environment was published, but final cleanup or durability could not be confirmed. "
    "Inspect the local file before retrying."
)


def _credential_document(**web_overrides: object) -> dict[str, object]:
    web: dict[str, object] = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "redirect_uris": [DEFAULT_REDIRECT_URI],
        "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    web.update(web_overrides)
    return {"web": web}


def _write_json(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _script_in_fake_checkout(tmp_path: Path) -> tuple[Path, Path]:
    assert SCRIPT_SOURCE.is_file(), "the credential installer must exist"
    checkout = tmp_path / "checkout"
    script = checkout / "scripts" / SCRIPT_SOURCE.name
    script.parent.mkdir(parents=True)
    shutil.copy2(SCRIPT_SOURCE, script)
    return checkout, script


def _run(
    script: Path, *arguments: str, cwd: Path, timeout: float | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *arguments],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def _assert_secret_absent(result: subprocess.CompletedProcess[str], *secrets: str) -> None:
    output = f"{result.stdout}\n{result.stderr}"
    _assert_no_secret(output, *secrets, message="credential value appeared in process output")


def _assert_success(result: subprocess.CompletedProcess[str], *secrets: str) -> None:
    _assert_secret_absent(result, *secrets)
    assert result.returncode == 0, f"expected success, received exit status {result.returncode}"


def _assert_failure(result: subprocess.CompletedProcess[str], *secrets: str) -> None:
    _assert_secret_absent(result, *secrets)
    assert result.returncode != 0, "expected a controlled validation failure"


def _contains_any_secret(value: str, *secrets: str) -> bool:
    return any(secret in value for secret in secrets)


def _assert_no_secret(value: str, *secrets: str, message: str) -> None:
    if _contains_any_secret(value, *secrets):
        pytest.fail(message, pytrace=False)


def _load_installer_module(script: Path):
    module_name = f"google_health_credentials_test_{uuid.uuid4().hex}"
    module_spec = importlib.util.spec_from_file_location(module_name, script)
    assert module_spec is not None
    assert module_spec.loader is not None
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[module_name] = module
    module_spec.loader.exec_module(module)
    return module


def test_install_writes_a_private_shell_environment_without_enabling_google_health(
    tmp_path: Path,
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = _write_json(tmp_path / "client.json", _credential_document())
    env_file = checkout / ".local" / "google-health" / "environment.sh"
    root_env = checkout / ".env"
    root_env.write_text("GOOGLE_HEALTH_ENABLED=false\n", encoding="utf-8")

    result = _run(script, "install", str(source), cwd=checkout)

    _assert_success(result, CLIENT_SECRET, CLIENT_ID)
    assert DEFAULT_REDIRECT_URI in result.stdout
    assert "local format validated; Google API access not tested" in result.stdout
    assert env_file.is_file()
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    assert env_file.stat().st_nlink == 1
    assert stat.S_IMODE(env_file.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(env_file.parent.parent.stat().st_mode) == 0o700
    content = env_file.read_text(encoding="utf-8")
    assert "export GOOGLE_OAUTH_CLIENT_ID=" in content
    assert "export GOOGLE_OAUTH_CLIENT_SECRET=" in content
    assert "export GOOGLE_OAUTH_REDIRECT_URI=" in content
    assert "GOOGLE_HEALTH_ENABLED" not in content
    assert root_env.read_text(encoding="utf-8") == "GOOGLE_HEALTH_ENABLED=false\n"


def test_environment_file_preserves_shell_metacharacters_without_executing_them(
    tmp_path: Path,
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = _write_json(tmp_path / "client.json", _credential_document())
    result = _run(script, "install", str(source), cwd=checkout)
    _assert_success(result, CLIENT_SECRET, CLIENT_ID)
    env_file = checkout / ".local" / "google-health" / "environment.sh"

    for shell in ("bash", "zsh"):
        shell_path = shutil.which(shell)
        if shell_path is None:
            continue
        environment = os.environ.copy()
        environment["EXPECTED_CLIENT_SECRET"] = CLIENT_SECRET
        environment["EXPECTED_CLIENT_ID"] = CLIENT_ID
        sourced = subprocess.run(
            [
                shell_path,
                "-c",
                (
                    'set -eu; . "$1"; '
                    '[ "$GOOGLE_OAUTH_CLIENT_SECRET" = "$EXPECTED_CLIENT_SECRET" ]; '
                    '[ "$GOOGLE_OAUTH_CLIENT_ID" = "$EXPECTED_CLIENT_ID" ]'
                ),
                "source-environment",
                str(env_file),
            ],
            cwd=checkout,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        _assert_success(sourced, CLIENT_SECRET, CLIENT_ID)


def test_check_validates_without_writing_a_local_environment_file(tmp_path: Path) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = _write_json(tmp_path / "client.json", _credential_document())

    result = _run(script, "check", str(source), cwd=checkout)

    _assert_success(result, CLIENT_SECRET, CLIENT_ID)
    assert DEFAULT_REDIRECT_URI in result.stdout
    assert not (checkout / ".local").exists()


@pytest.mark.parametrize(
    "case",
    [
        "installed-client",
        "service-account",
        "api-key",
        "web-not-object",
        "redirect-mismatch",
        "wrong-client-suffix",
        "empty-secret",
        "wrong-auth-endpoint",
        "wrong-token-endpoint",
    ],
)
def test_install_rejects_invalid_credential_documents_without_partial_state(
    tmp_path: Path, case: str
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    documents: dict[str, dict[str, object]] = {
        "installed-client": {"installed": {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}},
        "service-account": {"service_account": {"private_key": CLIENT_SECRET}},
        "api-key": {"api_key": CLIENT_SECRET},
        "web-not-object": {"web": []},
        "redirect-mismatch": _credential_document(redirect_uris=["http://127.0.0.1:9999/other"]),
        "wrong-client-suffix": _credential_document(client_id="credential-test.example.test"),
        "empty-secret": _credential_document(client_secret=""),
        "wrong-auth-endpoint": _credential_document(auth_uri="https://example.test/oauth"),
        "wrong-token-endpoint": _credential_document(token_uri="https://example.test/token"),
    }
    document = documents[case]
    source = _write_json(tmp_path / "invalid-client.json", document)

    result = _run(script, "install", str(source), cwd=checkout)

    _assert_failure(result, CLIENT_SECRET, CLIENT_ID)
    assert not (checkout / ".local").exists()


@pytest.mark.parametrize(
    "redirect_uri",
    [
        "http://example.test/oauth/callback",
        "http://127.0.0.1:8765/oauth/callback?code=temporary",
        "http://127.0.0.1:8765/oauth/callback#fragment",
        "http://user:password@127.0.0.1:8765/oauth/callback",
    ],
)
def test_install_rejects_unsafe_redirect_uris_without_writing(
    tmp_path: Path, redirect_uri: str
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = _write_json(
        tmp_path / "client.json", _credential_document(redirect_uris=[redirect_uri])
    )

    result = _run(script, "install", str(source), "--redirect-uri", redirect_uri, cwd=checkout)

    _assert_failure(result, CLIENT_SECRET, CLIENT_ID)
    assert not (checkout / ".local").exists()


def test_install_refuses_to_overwrite_an_existing_environment_file_without_replace(
    tmp_path: Path,
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = _write_json(tmp_path / "client.json", _credential_document())
    first = _run(script, "install", str(source), cwd=checkout)
    _assert_success(first, CLIENT_SECRET, CLIENT_ID)
    env_file = checkout / ".local" / "google-health" / "environment.sh"
    original = env_file.read_bytes()

    second = _run(script, "install", str(source), cwd=checkout)

    _assert_failure(second, CLIENT_SECRET, CLIENT_ID)
    assert env_file.read_bytes() == original
    replaced = _run(script, "install", str(source), "--replace", cwd=checkout)
    _assert_success(replaced, CLIENT_SECRET, CLIENT_ID)


def test_install_rejects_symlinked_or_hardlinked_destination(tmp_path: Path) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = _write_json(tmp_path / "client.json", _credential_document())
    destination_parent = checkout / ".local" / "google-health"
    destination_parent.mkdir(parents=True)
    destination = destination_parent / "environment.sh"
    protected = tmp_path / "protected-environment.sh"
    protected.write_text("protected\n", encoding="utf-8")
    destination.symlink_to(protected)

    symlink_result = _run(script, "install", str(source), "--replace", cwd=checkout)

    _assert_failure(symlink_result, CLIENT_SECRET, CLIENT_ID)
    assert protected.read_text(encoding="utf-8") == "protected\n"
    destination.unlink()
    os.link(protected, destination)
    hardlink_result = _run(script, "install", str(source), "--replace", cwd=checkout)

    _assert_failure(hardlink_result, CLIENT_SECRET, CLIENT_ID)
    assert protected.read_text(encoding="utf-8") == "protected\n"


def test_install_rejects_a_symlinked_output_directory(tmp_path: Path) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = _write_json(tmp_path / "client.json", _credential_document())
    local = checkout / ".local"
    local.mkdir()
    protected_directory = tmp_path / "protected-directory"
    protected_directory.mkdir()
    (local / "google-health").symlink_to(protected_directory, target_is_directory=True)

    result = _run(script, "install", str(source), cwd=checkout)

    _assert_failure(result, CLIENT_SECRET, CLIENT_ID)
    assert not (protected_directory / "environment.sh").exists()


def test_install_rejects_non_regular_or_oversized_source_files(tmp_path: Path) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = _write_json(tmp_path / "client.json", _credential_document())
    source_link = tmp_path / "client-link.json"
    source_link.symlink_to(source)
    symlink_result = _run(script, "install", str(source_link), cwd=checkout)
    _assert_failure(symlink_result, CLIENT_SECRET, CLIENT_ID)
    assert not (checkout / ".local").exists()

    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b"{" + b" " * (64 * 1024))
    oversized_result = _run(script, "install", str(oversized), cwd=checkout)
    _assert_failure(oversized_result, CLIENT_SECRET, CLIENT_ID)
    assert not (checkout / ".local").exists()


def test_install_rejects_a_fifo_source_without_blocking(tmp_path: Path) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = tmp_path / "credential-pipe"
    os.mkfifo(source)

    try:
        result = _run(script, "install", str(source), cwd=checkout, timeout=1)
    except subprocess.TimeoutExpired:
        pytest.fail("credential installer blocked while opening a FIFO source")

    _assert_failure(result, CLIENT_SECRET, CLIENT_ID)
    assert not (checkout / ".local").exists()


def test_install_without_replace_does_not_clobber_a_concurrent_output(
    tmp_path: Path, monkeypatch
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    installer = _load_installer_module(script)
    credential = installer.GoogleWebOAuthCredential(
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        redirect_uri=DEFAULT_REDIRECT_URI,
    )
    destination = checkout / ".local" / "google-health" / "environment.sh"
    concurrent_content = b"concurrent writer\n"
    original_link = os.link

    def create_competing_destination(*args, **kwargs):
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as competing_file:
            competing_file.write(concurrent_content)
        return original_link(*args, **kwargs)

    monkeypatch.setattr(installer.os, "link", create_competing_destination)

    with pytest.raises(installer.OutputSafetyError):
        installer._install_environment(credential, replace=False)

    assert destination.read_bytes() == concurrent_content


def test_deeply_nested_json_has_a_controlled_failure(tmp_path: Path) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    source = tmp_path / "deeply-nested.json"
    source.write_text("[" * 2_000 + "]" * 2_000, encoding="utf-8")

    result = _run(script, "check", str(source), cwd=checkout)

    _assert_failure(result, CLIENT_SECRET, CLIENT_ID)
    assert result.returncode == 2, "deeply nested JSON must be a controlled validation failure"
    assert not (checkout / ".local").exists()


def test_credential_object_repr_does_not_reveal_the_client_secret(tmp_path: Path) -> None:
    _, script = _script_in_fake_checkout(tmp_path)
    installer = _load_installer_module(script)
    repr_client_id = "credential-client-id-sentinel.apps.googleusercontent.com"
    repr_secret = "credential-repr-sentinel"
    credential = installer.GoogleWebOAuthCredential(
        client_id=repr_client_id,
        client_secret=repr_secret,
        redirect_uri=DEFAULT_REDIRECT_URI,
    )

    rendered = repr(credential)

    _assert_no_secret(
        rendered,
        repr_client_id,
        repr_secret,
        message="credential repr leaked a credential value",
    )


def test_directory_fsync_failure_reports_published_environment_without_secrets(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    installer = _load_installer_module(script)
    source = _write_json(tmp_path / "client.json", _credential_document())
    original_fsync = os.fsync
    fsync_calls = 0

    def fail_only_directory_fsync(descriptor: int) -> None:
        nonlocal fsync_calls
        fsync_calls += 1
        if fsync_calls == 2:
            raise OSError("injected directory fsync failure")
        original_fsync(descriptor)

    monkeypatch.setattr(installer.os, "fsync", fail_only_directory_fsync)

    exit_code = installer.main(["install", str(source)])
    captured = capsys.readouterr()

    assert exit_code == 2
    _assert_no_secret(
        f"{captured.out}\n{captured.err}",
        CLIENT_ID,
        CLIENT_SECRET,
        message="directory fsync error leaked a credential value",
    )
    assert PUBLICATION_UNCERTAIN_MESSAGE in captured.err
    assert (checkout / ".local" / "google-health" / "environment.sh").is_file()


def test_post_link_cleanup_failure_reports_published_environment_without_secrets(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    installer = _load_installer_module(script)
    source = _write_json(tmp_path / "client.json", _credential_document())
    original_unlink = os.unlink
    temporary_unlink_failed = False

    def fail_first_temporary_unlink(path, *args, **kwargs):
        nonlocal temporary_unlink_failed
        if not temporary_unlink_failed and str(path).startswith(".environment.sh."):
            temporary_unlink_failed = True
            raise OSError("injected temporary cleanup failure")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(installer.os, "unlink", fail_first_temporary_unlink)

    exit_code = installer.main(["install", str(source)])
    captured = capsys.readouterr()

    assert exit_code == 2
    _assert_no_secret(
        f"{captured.out}\n{captured.err}",
        CLIENT_ID,
        CLIENT_SECRET,
        message="temporary cleanup error leaked a credential value",
    )
    assert PUBLICATION_UNCERTAIN_MESSAGE in captured.err
    assert (checkout / ".local" / "google-health" / "environment.sh").is_file()


def test_link_failure_does_not_claim_the_environment_was_published(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    checkout, script = _script_in_fake_checkout(tmp_path)
    installer = _load_installer_module(script)
    source = _write_json(tmp_path / "client.json", _credential_document())

    def fail_link(*args, **kwargs):
        del args, kwargs
        raise OSError("injected link failure")

    monkeypatch.setattr(installer.os, "link", fail_link)

    exit_code = installer.main(["install", str(source)])
    captured = capsys.readouterr()

    assert exit_code == 2
    _assert_no_secret(
        f"{captured.out}\n{captured.err}",
        CLIENT_ID,
        CLIENT_SECRET,
        message="link error leaked a credential value",
    )
    assert "The local credential environment file was not changed." in captured.err
    assert PUBLICATION_UNCERTAIN_MESSAGE not in captured.err
    assert not (checkout / ".local" / "google-health" / "environment.sh").exists()


def test_settings_keep_google_oauth_secret_repr_safe() -> None:
    settings = Settings(
        google_oauth_client_id=CLIENT_ID,
        google_oauth_client_secret=CLIENT_SECRET,
        google_oauth_redirect_uri=DEFAULT_REDIRECT_URI,
    )

    rendered = f"{settings!r}\n{settings.google_oauth_client_secret!r}"

    _assert_no_secret(rendered, CLIENT_SECRET, message="settings repr leaked a secret")
    assert settings.google_oauth_client_secret is not None
    assert settings.google_oauth_client_secret.get_secret_value() == CLIENT_SECRET, (
        "configured secret did not round-trip"
    )
