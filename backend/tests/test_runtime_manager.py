from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_HELPER = REPOSITORY_ROOT / "scripts" / "runtime.py"


def _runtime(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(RUNTIME_HELPER), *arguments],
        check=False,
        capture_output=True,
        text=True,
    )


def _start_sleeper(tmp_path: Path, name: str) -> tuple[Path, int, dict[str, object]]:
    metadata_dir = tmp_path / "metadata"
    started = _runtime(
        "start",
        "--metadata-dir",
        str(metadata_dir),
        "--name",
        name,
        "--cwd",
        str(tmp_path),
        "--log",
        str(tmp_path / "logs" / f"{name}.log"),
        "--",
        sys.executable,
        "-c",
        "import time\ntime.sleep(30)",
    )
    assert started.returncode == 0, started.stderr
    record_path = metadata_dir / f"{name}.json"
    record = json.loads(record_path.read_text())
    return record_path, int(record["pid"]), record


def _assert_process_stopped(pid: int) -> None:
    for _ in range(20):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    os.kill(pid, signal.SIGKILL)
    raise AssertionError("runtime manager did not stop its matching child process")


def test_runtime_manager_stops_only_a_matching_recorded_process(tmp_path) -> None:
    metadata_dir = tmp_path / "metadata"
    record_path, pid, record = _start_sleeper(tmp_path, "sleeper")
    assert os.kill(pid, 0) is None
    assert record_path.stat().st_mode & 0o777 == 0o600
    assert metadata_dir.stat().st_mode & 0o777 == 0o700
    assert (
        _runtime("status", "--metadata-dir", str(metadata_dir), "--name", "sleeper").returncode == 0
    )
    assert (
        _runtime("forget-dead", "--metadata-dir", str(metadata_dir), "--name", "sleeper").returncode
        != 0
    )

    tampered = dict(record)
    tampered["process_command"] = "different process identity"
    record_path.write_text(json.dumps(tampered))
    record_path.chmod(0o600)
    refused = _runtime("stop", "--metadata-dir", str(metadata_dir), "--name", "sleeper")
    assert refused.returncode != 0
    assert os.kill(pid, 0) is None

    record_path.write_text(json.dumps(record))
    record_path.chmod(0o600)
    stopped = _runtime("stop", "--metadata-dir", str(metadata_dir), "--name", "sleeper")
    assert stopped.returncode == 0, stopped.stderr
    _assert_process_stopped(pid)
    assert not record_path.exists()
    assert (
        _runtime("forget-dead", "--metadata-dir", str(metadata_dir), "--name", "sleeper").returncode
        == 0
    )


def test_runtime_manager_validates_every_quiesce_target_before_any_signal(tmp_path) -> None:
    metadata_dir = tmp_path / "metadata"
    api_path, api_pid, api_record = _start_sleeper(tmp_path, "api")
    worker_path, worker_pid, worker_record = _start_sleeper(tmp_path, "worker")
    try:
        tampered = dict(worker_record)
        tampered["cwd"] = str(tmp_path / "wrong-working-directory")
        worker_path.write_text(json.dumps(tampered))
        worker_path.chmod(0o600)

        refused = _runtime(
            "stop-many",
            "--metadata-dir",
            str(metadata_dir),
            "--name",
            "api",
            "--name",
            "worker",
        )
        assert refused.returncode != 0
        assert os.kill(api_pid, 0) is None
        assert os.kill(worker_pid, 0) is None

        worker_path.write_text(json.dumps(worker_record))
        worker_path.chmod(0o600)
        stopped = _runtime(
            "stop-many",
            "--metadata-dir",
            str(metadata_dir),
            "--name",
            "api",
            "--name",
            "worker",
        )
        assert stopped.returncode == 0, stopped.stderr
        _assert_process_stopped(api_pid)
        _assert_process_stopped(worker_pid)
    finally:
        for pid in (api_pid, worker_pid):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                continue
            os.kill(pid, signal.SIGKILL)
        api_path.unlink(missing_ok=True)
        worker_path.unlink(missing_ok=True)


def test_runtime_manager_rejects_symlinked_metadata_or_log_roots_without_touching_target(
    tmp_path,
) -> None:
    external = tmp_path / "external"
    external.mkdir(mode=0o755)
    external.chmod(0o755)
    metadata_link = tmp_path / "metadata-link"
    metadata_link.symlink_to(external, target_is_directory=True)

    metadata_refused = _runtime(
        "status",
        "--metadata-dir",
        str(metadata_link),
        "--name",
        "api",
    )
    assert metadata_refused.returncode != 0
    assert external.stat().st_mode & 0o777 == 0o755
    assert not list(external.iterdir())

    metadata_dir = tmp_path / "metadata"
    log_link = tmp_path / "log-link"
    log_link.symlink_to(external, target_is_directory=True)
    log_refused = _runtime(
        "start",
        "--metadata-dir",
        str(metadata_dir),
        "--name",
        "api",
        "--cwd",
        str(tmp_path),
        "--log",
        str(log_link / "api.log"),
        "--",
        sys.executable,
        "-c",
        "import time\ntime.sleep(30)",
    )
    assert log_refused.returncode != 0
    assert external.stat().st_mode & 0o777 == 0o755
    assert not list(external.iterdir())


def test_runtime_manager_refuses_an_occupied_loopback_port() -> None:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = int(listener.getsockname()[1])
    try:
        occupied = _runtime(
            "assert-loopback-port",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        )
        assert occupied.returncode != 0
        assert "unavailable" in occupied.stderr
    finally:
        listener.close()

    available = _runtime(
        "assert-loopback-port",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    )
    assert available.returncode == 0, available.stderr
