from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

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


def _write_postgres_log_harness(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Mirror the review fixture while sourcing the current launcher functions."""

    source = NATIVE_COMMAND.read_text(encoding="utf-8")
    launcher, separator, _ = source.rpartition('\nmain "$@"')
    assert separator
    harness = tmp_path / "postgres-log-harness.sh"
    harness.write_text(
        launcher
        + r"""
ROOT="${FIELDWORK_TEST_ROOT:?}"
LOCAL_ROOT_INPUT="${FIELDWORK_TEST_LOCAL_ROOT:?}"
INITDB="${FIELDWORK_TEST_INITDB:?}"
PG_CTL="${FIELDWORK_TEST_PG_CTL:?}"
PYTHON_BIN="${FIELDWORK_TEST_PYTHON:?}"

initialize_paths
case "${1:?operation is required}" in
  init)
    initialize_postgres_cluster
    ;;
  start)
    printf '14\n' > "$PGDATA/PG_VERSION"
    is_owned_running() { return 1; }
    runtime_forget_dead() { return 0; }
    port_is_unused() { return 0; }
    start_postgres
    ;;
  stop)
    printf '14\n' > "$PGDATA/PG_VERSION"
    is_owned_running() { return 0; }
    stop_postgres
    ;;
  *)
    exit 64
    ;;
esac
""",
        encoding="utf-8",
    )
    harness.chmod(0o700)
    initdb = tmp_path / "stub-initdb"
    initdb.write_text(
        '#!/bin/sh\nprintf "probe initdb output\\n"\nprintf "14\\n" > "$2/PG_VERSION"\n'
    )
    initdb.chmod(0o700)
    pg_ctl = tmp_path / "stub-pg-ctl"
    pg_ctl.write_text('#!/bin/sh\nprintf "probe pg_ctl output\\n"\n')
    pg_ctl.chmod(0o700)
    return harness, initdb, pg_ctl


@pytest.mark.parametrize("operation", ("init", "start", "stop"))
def test_native_postgres_log_symlink_is_refused_before_every_write(
    tmp_path, operation: str
) -> None:
    """The independent review fixture found every PostgreSQL log redirect path."""

    harness, initdb, pg_ctl = _write_postgres_log_harness(tmp_path)
    external_target = tmp_path / "outside-owned-runtime.txt"
    original = "original sentinel\n"
    external_target.write_text(original, encoding="utf-8")
    local_root = REPOSITORY_ROOT / ".local" / f"postgres-log-link-{uuid.uuid4().hex}"
    postgres_log = local_root / "logs" / "postgres.log"
    postgres_log.parent.mkdir(parents=True)
    postgres_log.symlink_to(external_target)
    try:
        result = subprocess.run(
            ["/bin/bash", str(harness), operation],
            cwd=tmp_path,
            env={
                **os.environ,
                "FIELDWORK_TEST_ROOT": str(REPOSITORY_ROOT),
                "FIELDWORK_TEST_LOCAL_ROOT": str(local_root),
                "FIELDWORK_TEST_INITDB": str(initdb),
                "FIELDWORK_TEST_PG_CTL": str(pg_ctl),
                "FIELDWORK_TEST_PYTHON": sys.executable,
            },
            check=False,
            capture_output=True,
            text=True,
        )
    finally:
        postgres_log.unlink(missing_ok=True)
        shutil.rmtree(local_root, ignore_errors=True)

    assert result.returncode != 0
    assert "PostgreSQL log" in result.stderr
    assert external_target.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("operation", ("init", "start", "stop"))
def test_native_postgres_log_rejects_a_nonregular_leaf(tmp_path, operation: str) -> None:
    harness, initdb, pg_ctl = _write_postgres_log_harness(tmp_path)
    local_root = REPOSITORY_ROOT / ".local" / f"postgres-log-directory-{uuid.uuid4().hex}"
    postgres_log = local_root / "logs" / "postgres.log"
    postgres_log.mkdir(parents=True)
    try:
        result = subprocess.run(
            ["/bin/bash", str(harness), operation],
            cwd=tmp_path,
            env={
                **os.environ,
                "FIELDWORK_TEST_ROOT": str(REPOSITORY_ROOT),
                "FIELDWORK_TEST_LOCAL_ROOT": str(local_root),
                "FIELDWORK_TEST_INITDB": str(initdb),
                "FIELDWORK_TEST_PG_CTL": str(pg_ctl),
                "FIELDWORK_TEST_PYTHON": sys.executable,
            },
            check=False,
            capture_output=True,
            text=True,
        )
    finally:
        shutil.rmtree(local_root, ignore_errors=True)

    assert result.returncode != 0
    assert "PostgreSQL log" in result.stderr


def test_native_postgres_log_is_created_as_a_private_regular_file(tmp_path) -> None:
    harness, initdb, pg_ctl = _write_postgres_log_harness(tmp_path)
    local_root = REPOSITORY_ROOT / ".local" / f"postgres-log-create-{uuid.uuid4().hex}"
    postgres_log = local_root / "logs" / "postgres.log"
    try:
        result = subprocess.run(
            ["/bin/bash", str(harness), "init"],
            cwd=tmp_path,
            env={
                **os.environ,
                "FIELDWORK_TEST_ROOT": str(REPOSITORY_ROOT),
                "FIELDWORK_TEST_LOCAL_ROOT": str(local_root),
                "FIELDWORK_TEST_INITDB": str(initdb),
                "FIELDWORK_TEST_PG_CTL": str(pg_ctl),
                "FIELDWORK_TEST_PYTHON": sys.executable,
            },
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert postgres_log.is_file()
        assert not postgres_log.is_symlink()
        assert postgres_log.stat().st_mode & 0o777 == 0o600
        assert "probe initdb output" in postgres_log.read_text(encoding="utf-8")
    finally:
        shutil.rmtree(local_root, ignore_errors=True)
