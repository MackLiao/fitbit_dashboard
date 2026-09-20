from __future__ import annotations

import importlib.util
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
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


def _runtime_module():
    spec = importlib.util.spec_from_file_location("fieldwork_runtime_test", RUNTIME_HELPER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _cleanup_known_fixture_processes(pids: list[int], tmp_path: Path) -> None:
    """Signal only matching fixture children, never a bare PID that could be reused."""

    runtime = _runtime_module()
    alive: list[int] = []
    for pid in pids:
        try:
            identity = runtime._identity(pid)
        except (runtime.MissingProcess, runtime.RuntimeErrorSafe):
            continue
        if (
            identity.cwd != str(tmp_path.resolve())
            or "time.sleep(30)" not in identity.process_command
        ):
            continue
        os.kill(pid, signal.SIGTERM)
        alive.append(pid)
    time.sleep(0.1)
    for pid in alive:
        try:
            identity = runtime._identity(pid)
        except (runtime.MissingProcess, runtime.RuntimeErrorSafe):
            continue
        if (
            identity.cwd != str(tmp_path.resolve())
            or "time.sleep(30)" not in identity.process_command
        ):
            continue
        os.kill(pid, signal.SIGKILL)


def _write_racing_runtime_wrapper(tmp_path: Path) -> Path:
    """Synchronize the test-only metadata check without modifying runtime production code."""

    wrapper = tmp_path / "race-runtime-start.py"
    wrapper.write_text(
        "import importlib.util\n"
        "import os\n"
        "from pathlib import Path\n"
        "import sys\n"
        "import time\n\n"
        "runtime_path = Path(os.environ['FIELDWORK_TEST_RUNTIME'])\n"
        "spec = importlib.util.spec_from_file_location('race_runtime', runtime_path)\n"
        "runtime = importlib.util.module_from_spec(spec)\n"
        "sys.modules[spec.name] = runtime\n"
        "spec.loader.exec_module(runtime)\n"
        "metadata_path = Path(os.environ['FIELDWORK_TEST_METADATA'])\n"
        "barrier = Path(os.environ['FIELDWORK_TEST_BARRIER'])\n"
        "original_exists = Path.exists\n"
        "gated = False\n\n"
        "def synchronized_exists(path):\n"
        "    global gated\n"
        "    exists = original_exists(path)\n"
        "    if path == metadata_path and not exists and not gated:\n"
        "        gated = True\n"
        "        (barrier / f'arrived-{os.getpid()}').write_text('arrived\\n')\n"
        "        deadline = time.monotonic() + 0.5\n"
        "        while len(list(barrier.glob('arrived-*'))) < 2 and time.monotonic() < deadline:\n"
        "            time.sleep(0.01)\n"
        "    return exists\n\n"
        "runtime.Path.exists = synchronized_exists\n"
        "raise SystemExit(runtime.main(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    return wrapper


def test_runtime_manager_serializes_concurrent_same_name_admission(tmp_path) -> None:
    """Two invocations must not publish competing ownership for one service name."""

    metadata_dir = tmp_path / "metadata"
    log_dir = tmp_path / "logs"
    barrier = tmp_path / "barrier"
    metadata_dir.mkdir(mode=0o700)
    log_dir.mkdir(mode=0o700)
    barrier.mkdir(mode=0o700)
    wrapper = _write_racing_runtime_wrapper(tmp_path)
    command = [
        sys.executable,
        str(wrapper),
        "start",
        "--metadata-dir",
        str(metadata_dir),
        "--name",
        "concurrent-sleeper",
        "--cwd",
        str(tmp_path),
        "--log",
        str(log_dir / "sleeper.log"),
        "--",
        sys.executable,
        "-c",
        "import time\ntime.sleep(30)",
    ]
    environment = {
        **os.environ,
        "FIELDWORK_TEST_RUNTIME": str(RUNTIME_HELPER),
        "FIELDWORK_TEST_METADATA": str(metadata_dir / "concurrent-sleeper.json"),
        "FIELDWORK_TEST_BARRIER": str(barrier),
    }
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(subprocess.run, command, capture_output=True, env=environment, text=True)
            for _ in range(2)
        ]
        starts = [future.result(timeout=10) for future in futures]
    started_pids = [
        int(match.group(1))
        for result in starts
        if (match := re.search(r"started \(pid (\d+)\)", result.stdout))
    ]
    record_path = metadata_dir / "concurrent-sleeper.json"
    try:
        assert [result.returncode for result in starts] == [0, 0]
        assert len(started_pids) == 1
        assert sum("already running" in result.stdout for result in starts) == 1

        record = json.loads(record_path.read_text())
        assert record["pid"] == started_pids[0]
        stopped = _runtime(
            "stop",
            "--metadata-dir",
            str(metadata_dir),
            "--name",
            "concurrent-sleeper",
        )
        assert stopped.returncode == 0, stopped.stderr
        _assert_process_stopped(started_pids[0])
        assert not record_path.exists()
    finally:
        _cleanup_known_fixture_processes(started_pids, tmp_path)


def test_runtime_manager_releases_admission_lock_after_a_start_failure(tmp_path) -> None:
    metadata_dir = tmp_path / "metadata"
    log_dir = tmp_path / "logs"
    failed = _runtime(
        "start",
        "--metadata-dir",
        str(metadata_dir),
        "--name",
        "failed-sleeper",
        "--cwd",
        str(tmp_path),
        "--log",
        str(log_dir / "sleeper.log"),
        "--",
        sys.executable,
        "-c",
        "pass",
    )
    assert failed.returncode != 0
    assert not (metadata_dir / "failed-sleeper.json").exists()

    record_path, pid, _ = _start_sleeper(tmp_path, "failed-sleeper")
    try:
        stopped = _runtime(
            "stop",
            "--metadata-dir",
            str(metadata_dir),
            "--name",
            "failed-sleeper",
        )
        assert stopped.returncode == 0, stopped.stderr
        _assert_process_stopped(pid)
        assert not record_path.exists()
    finally:
        _cleanup_known_fixture_processes([pid], tmp_path)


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


def test_runtime_manager_rejects_a_symlinked_operation_lock_without_touching_target(
    tmp_path,
) -> None:
    external = tmp_path / "external-operation-lock"
    external.mkdir(mode=0o755)
    external.chmod(0o755)
    lock_link = tmp_path / "operation-lock-link"
    lock_link.symlink_to(external, target_is_directory=True)

    refused = _runtime(
        "with-operation-lock",
        "--lock-dir",
        str(lock_link),
        "--",
        sys.executable,
        "-c",
        "pass",
    )

    assert refused.returncode != 0
    assert "symbolic link" in refused.stderr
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
