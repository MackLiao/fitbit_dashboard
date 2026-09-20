from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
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
    assert "export IBM_TELEMETRY_DISABLED=true" in command_source
    assert command_source.index("export IBM_TELEMETRY_DISABLED=true") < command_source.index(
        '"$PNPM_BIN" --dir "$ROOT/frontend" --store-dir "$CACHE_DIR/pnpm-store" install'
    )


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


def test_native_status_does_not_create_private_runtime_state(tmp_path) -> None:
    local_root = REPOSITORY_ROOT / ".local" / f"native-status-{uuid.uuid4().hex}"
    try:
        result = subprocess.run(
            ["/bin/bash", str(NATIVE_COMMAND), "status"],
            cwd=tmp_path,
            env={
                **os.environ,
                "FIELDWORK_LOCAL_ROOT": str(local_root),
                "FIELDWORK_PYTHON_BIN": sys.executable,
                "FIELDWORK_NATIVE_API_PORT": "59999",
            },
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert not local_root.exists()
    finally:
        shutil.rmtree(local_root, ignore_errors=True)


def _write_operation_lock_harness(tmp_path: Path) -> Path:
    """Load the current command surface with only disposable service adapters."""

    source = NATIVE_COMMAND.read_text(encoding="utf-8")
    launcher, separator, _ = source.rpartition('\nmain "$@"')
    assert separator
    harness = tmp_path / "operation-lock-harness.sh"
    harness.write_text(
        launcher
        + r"""
ROOT="${FIELDWORK_TEST_ROOT:?}"
SCRIPT_DIR="$ROOT/scripts"
FIELDWORK_SCRIPT="${BASH_SOURCE[0]}"
DEFAULT_LOCAL_ROOT="$ROOT/.local/stage5-native"
LOCAL_ROOT_INPUT="${FIELDWORK_TEST_LOCAL_ROOT:?}"
RUNTIME_HELPER="${FIELDWORK_TEST_RUNTIME:?}"
PYTHON_BIN="${FIELDWORK_TEST_PYTHON:?}"
PG_PORT=59997
API_PORT=59998
WEB_PORT=59999

initialize_paths() {
  LOCAL_ROOT="$LOCAL_ROOT_INPUT"
  STATE_DIR="$LOCAL_ROOT/runtime"
  METADATA_DIR="$STATE_DIR/services"
  LOG_DIR="$LOCAL_ROOT/logs"
  CACHE_DIR="$LOCAL_ROOT/cache"
  TMP_DIR="$LOCAL_ROOT/tmp"
  VENV_DIR="$LOCAL_ROOT/venv"
  PGDATA="$LOCAL_ROOT/postgres"
  PRIVATE_ROOT="$LOCAL_ROOT/private-data"
  BACKUP_ROOT="$LOCAL_ROOT/backups"
  RESTORE_ROOT="$LOCAL_ROOT/restores"
  RUNTIME_ENV="$STATE_DIR/runtime.env"
  RUNTIME_HELPER="${FIELDWORK_TEST_RUNTIME:?}"
  BACKUP_HELPER="${FIELDWORK_TEST_BACKUP:?}"
  local count=0
  if [[ -f "$LOCAL_ROOT/initialize-count" ]]; then
    count="$(cat "$LOCAL_ROOT/initialize-count")"
  fi
  printf '%s\n' "$((count + 1))" > "$LOCAL_ROOT/initialize-count"
  chmod 600 "$LOCAL_ROOT/initialize-count"
}

resolve_python() { :; }
resolve_postgres() {
  PG_DUMP=fixture-unused
  PSQL=fixture-unused
}
resolve_node() { :; }
resolve_uv() { :; }
load_runtime_env() { :; }
start_postgres() { :; }
quality_start_service() {
  "$PYTHON_BIN" "$RUNTIME_HELPER" start \
    --metadata-dir "$METADATA_DIR" \
    --name "$1" \
    --cwd "$LOCAL_ROOT" \
    --log "$LOG_DIR/$1.log" \
    -- "$PYTHON_BIN" -c 'import time; time.sleep(30)'
}
start_api() { quality_start_service api; }
start_worker() { quality_start_service worker; }
start_web() { quality_start_service web; }

main "$@"
""",
        encoding="utf-8",
    )
    harness.chmod(0o700)
    return harness


def _create_operation_lock_fixture() -> tuple[Path, Path]:
    local_root = REPOSITORY_ROOT / ".local" / f"operation-lock-{uuid.uuid4().hex}"
    for relative in ("runtime/services", "logs", "backups", "private-data", "venv/bin"):
        (local_root / relative).mkdir(parents=True, mode=0o700, exist_ok=True)
    (local_root / "venv/bin/python").symlink_to(sys.executable)
    backup_helper = local_root / "fake-backup.py"
    backup_helper.write_text(
        "import os\n"
        "from pathlib import Path\n"
        "import sys\n"
        "import time\n\n"
        "fixture = Path(os.environ['FIELDWORK_TEST_LOCAL_ROOT'])\n"
        "entered = fixture / 'snapshot-entered'\n"
        "entered.write_text('after quiesce; before snapshot completion\\n')\n"
        "entered.chmod(0o600)\n"
        "if os.environ.get('FIELDWORK_TEST_BACKUP_MODE') == 'fail':\n"
        "    raise SystemExit(9)\n"
        "deadline = time.monotonic() + 10\n"
        "while not (fixture / 'release-snapshot').exists():\n"
        "    if time.monotonic() > deadline:\n"
        "        raise SystemExit(2)\n"
        "    time.sleep(0.02)\n",
        encoding="utf-8",
    )
    backup_helper.chmod(0o700)
    return local_root, backup_helper


def _operation_lock_environment(local_root: Path, backup_helper: Path) -> dict[str, str]:
    return {
        **os.environ,
        "FIELDWORK_TEST_ROOT": str(REPOSITORY_ROOT),
        "FIELDWORK_TEST_LOCAL_ROOT": str(local_root),
        "FIELDWORK_TEST_RUNTIME": str(REPOSITORY_ROOT / "scripts/runtime.py"),
        "FIELDWORK_TEST_BACKUP": str(backup_helper),
        "FIELDWORK_TEST_PYTHON": sys.executable,
    }


def _run_operation_lock_harness(
    harness: Path, environment: dict[str, str], *arguments: str, timeout: float = 10
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(harness), *arguments],
        check=False,
        capture_output=True,
        env=environment,
        text=True,
        timeout=timeout,
    )


def _stop_operation_lock_fixture(local_root: Path) -> None:
    metadata_dir = local_root / "runtime/services"
    for name in ("api", "worker", "web"):
        subprocess.run(
            [
                sys.executable,
                str(REPOSITORY_ROOT / "scripts/runtime.py"),
                "stop",
                "--metadata-dir",
                str(metadata_dir),
                "--name",
                name,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )


def test_native_backup_blocks_a_concurrent_start_before_initialization(tmp_path) -> None:
    local_root, backup_helper = _create_operation_lock_fixture()
    harness = _write_operation_lock_harness(tmp_path)
    environment = _operation_lock_environment(local_root, backup_helper)
    backup_process: subprocess.Popen[str] | None = None
    concurrent_start: subprocess.Popen[str] | None = None
    try:
        initial = _run_operation_lock_harness(harness, environment, "start")
        assert initial.returncode == 0, initial.stderr
        initial_records = {
            name: json.loads((local_root / f"runtime/services/{name}.json").read_text())
            for name in ("api", "worker")
        }

        backup_process = subprocess.Popen(
            ["/bin/bash", str(harness), "backup", "operation-lock-fixture"],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 5
        while not (local_root / "snapshot-entered").exists():
            assert backup_process.poll() is None, "backup failed before its snapshot window"
            assert time.monotonic() < deadline, "backup did not reach its snapshot window"
            time.sleep(0.02)

        initialize_count = int((local_root / "initialize-count").read_text())
        assert not any(
            (local_root / f"runtime/services/{name}.json").exists() for name in ("api", "worker")
        )
        for record in initial_records.values():
            with pytest.raises(ProcessLookupError):
                os.kill(int(record["pid"]), 0)

        readable_status = _run_operation_lock_harness(harness, environment, "status")
        assert readable_status.returncode == 0, readable_status.stderr

        concurrent_start = subprocess.Popen(
            ["/bin/bash", str(harness), "start"],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.3)
        assert concurrent_start.poll() is None
        assert int((local_root / "initialize-count").read_text()) == initialize_count
        assert not any(
            (local_root / f"runtime/services/{name}.json").exists() for name in ("api", "worker")
        )

        (local_root / "release-snapshot").write_text("release\n", encoding="utf-8")
        backup_stdout, backup_stderr = backup_process.communicate(timeout=5)
        concurrent_stdout, concurrent_stderr = concurrent_start.communicate(timeout=5)
        assert backup_process.returncode == 0, backup_stderr
        assert concurrent_start.returncode == 0, concurrent_stderr
        assert "already running" in concurrent_stdout
        assert "started" in backup_stdout
        assert int((local_root / "initialize-count").read_text()) == initialize_count + 1
    finally:
        (local_root / "release-snapshot").write_text("release\n", encoding="utf-8")
        for process in (backup_process, concurrent_start):
            if process is not None and process.poll() is None:
                process.communicate(timeout=10)
        _stop_operation_lock_fixture(local_root)
        shutil.rmtree(local_root, ignore_errors=True)


def test_native_operation_lock_releases_after_backup_failure(tmp_path) -> None:
    local_root, backup_helper = _create_operation_lock_fixture()
    harness = _write_operation_lock_harness(tmp_path)
    environment = {
        **_operation_lock_environment(local_root, backup_helper),
        "FIELDWORK_TEST_BACKUP_MODE": "fail",
    }
    try:
        initial = _run_operation_lock_harness(harness, environment, "start")
        assert initial.returncode == 0, initial.stderr

        failed_backup = _run_operation_lock_harness(
            harness, environment, "backup", "operation-lock-failure"
        )
        assert failed_backup.returncode == 9, failed_backup.stderr
        assert (local_root / "snapshot-entered").exists()

        restarted = _run_operation_lock_harness(harness, environment, "start", timeout=3)
        assert restarted.returncode == 0, restarted.stderr
        assert all(
            (local_root / f"runtime/services/{name}.json").exists()
            for name in ("api", "worker", "web")
        )
    finally:
        _stop_operation_lock_fixture(local_root)
        shutil.rmtree(local_root, ignore_errors=True)


def test_native_operation_locks_do_not_block_independent_runtime_roots(tmp_path) -> None:
    first_root, first_backup = _create_operation_lock_fixture()
    second_root, second_backup = _create_operation_lock_fixture()
    harness = _write_operation_lock_harness(tmp_path)
    first_environment = _operation_lock_environment(first_root, first_backup)
    second_environment = _operation_lock_environment(second_root, second_backup)
    first_process: subprocess.Popen[str] | None = None
    second_process: subprocess.Popen[str] | None = None
    try:
        first_start = _run_operation_lock_harness(harness, first_environment, "start")
        second_start = _run_operation_lock_harness(harness, second_environment, "start")
        assert first_start.returncode == 0, first_start.stderr
        assert second_start.returncode == 0, second_start.stderr

        first_process = subprocess.Popen(
            ["/bin/bash", str(harness), "backup", "first-runtime"],
            env=first_environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        first_deadline = time.monotonic() + 5
        while not (first_root / "snapshot-entered").exists():
            assert first_process.poll() is None
            assert time.monotonic() < first_deadline
            time.sleep(0.02)

        second_process = subprocess.Popen(
            ["/bin/bash", str(harness), "backup", "second-runtime"],
            env=second_environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        second_deadline = time.monotonic() + 3
        while not (second_root / "snapshot-entered").exists():
            assert second_process.poll() is None
            assert time.monotonic() < second_deadline
            time.sleep(0.02)

        (first_root / "release-snapshot").write_text("release\n", encoding="utf-8")
        (second_root / "release-snapshot").write_text("release\n", encoding="utf-8")
        _, first_stderr = first_process.communicate(timeout=5)
        _, second_stderr = second_process.communicate(timeout=5)
        assert first_process.returncode == 0, first_stderr
        assert second_process.returncode == 0, second_stderr
    finally:
        for root in (first_root, second_root):
            (root / "release-snapshot").write_text("release\n", encoding="utf-8")
        for process in (first_process, second_process):
            if process is not None and process.poll() is None:
                process.communicate(timeout=10)
        _stop_operation_lock_fixture(first_root)
        _stop_operation_lock_fixture(second_root)
        shutil.rmtree(first_root, ignore_errors=True)
        shutil.rmtree(second_root, ignore_errors=True)


def test_native_operation_lock_defers_interrupt_until_snapshot_command_is_reaped(
    tmp_path,
) -> None:
    """A normal interruption must not unlock a backup while its child still runs."""

    local_root, backup_helper = _create_operation_lock_fixture()
    harness = _write_operation_lock_harness(tmp_path)
    environment = _operation_lock_environment(local_root, backup_helper)
    backup_process: subprocess.Popen[str] | None = None
    concurrent_start: subprocess.Popen[str] | None = None
    try:
        initial = _run_operation_lock_harness(harness, environment, "start")
        assert initial.returncode == 0, initial.stderr

        backup_process = subprocess.Popen(
            ["/bin/bash", str(harness), "backup", "operation-lock-interrupt"],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 5
        while not (local_root / "snapshot-entered").exists():
            assert backup_process.poll() is None, "backup failed before its snapshot window"
            assert time.monotonic() < deadline, "backup did not reach its snapshot window"
            time.sleep(0.02)

        os.kill(backup_process.pid, signal.SIGTERM)
        time.sleep(0.15)
        assert backup_process.poll() is None

        concurrent_start = subprocess.Popen(
            ["/bin/bash", str(harness), "start"],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.2)
        assert concurrent_start.poll() is None

        (local_root / "release-snapshot").write_text("release\n", encoding="utf-8")
        _, backup_stderr = backup_process.communicate(timeout=5)
        concurrent_stdout, concurrent_stderr = concurrent_start.communicate(timeout=5)
        assert backup_process.returncode == 128 + signal.SIGTERM, backup_stderr
        assert concurrent_start.returncode == 0, concurrent_stderr
        assert "already running" in concurrent_stdout
    finally:
        (local_root / "release-snapshot").write_text("release\n", encoding="utf-8")
        for process in (backup_process, concurrent_start):
            if process is not None and process.poll() is None:
                process.communicate(timeout=10)
        _stop_operation_lock_fixture(local_root)
        shutil.rmtree(local_root, ignore_errors=True)
