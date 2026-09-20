from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
NATIVE_COMMAND = REPOSITORY_ROOT / "scripts" / "fieldwork"


def test_native_command_help_resolves_the_checkout_outside_its_working_directory(tmp_path) -> None:
    result = subprocess.run(
        ["/bin/bash", str(NATIVE_COMMAND), "help"],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    for command in ("bootstrap", "start", "dev", "status", "stop", "test", "backup", "restore"):
        assert command in result.stdout
    assert "stage5-native" in result.stdout


def test_native_command_rejects_a_symlinked_local_root_before_writing_through_it(
    tmp_path,
) -> None:
    external = tmp_path / "external"
    external.mkdir(mode=0o755)
    external.chmod(0o755)
    link = REPOSITORY_ROOT / ".local" / f"native-root-link-{uuid.uuid4().hex}"
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(external, target_is_directory=True)
    try:
        result = subprocess.run(
            ["/bin/bash", str(NATIVE_COMMAND), "status"],
            cwd=tmp_path,
            env={**os.environ, "FIELDWORK_LOCAL_ROOT": str(link)},
            check=False,
            capture_output=True,
            text=True,
        )
    finally:
        link.unlink(missing_ok=True)

    assert result.returncode != 0
    assert "symbolic link" in result.stderr
    assert external.stat().st_mode & 0o777 == 0o755
    assert not list(external.iterdir())


def test_native_command_preflights_new_api_and_web_ports_and_rechecks_identity() -> None:
    command_source = NATIVE_COMMAND.read_text(encoding="utf-8")

    assert 'ensure_service_port_available_or_owned api "$API_PORT"' in command_source
    assert 'ensure_service_port_available_or_owned web "$WEB_PORT"' in command_source
    assert "assert_owned_service_after_readiness api" in command_source
    assert "assert_owned_service_after_readiness web" in command_source
    assert "assert-loopback-port" in command_source
    assert '--config.store-dir="$CACHE_DIR/pnpm-store" test' in command_source
    assert '--config.store-dir="$CACHE_DIR/pnpm-store" typecheck' in command_source
    assert '--config.store-dir="$CACHE_DIR/pnpm-store" build' in command_source
