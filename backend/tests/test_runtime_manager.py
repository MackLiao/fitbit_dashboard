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
from textwrap import dedent

import pytest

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


def test_runtime_manager_forgets_a_process_that_exits_during_cwd_lookup(
    tmp_path, monkeypatch
) -> None:
    """A process can exit after ps succeeds but before macOS lsof inspects cwd."""

    runtime = _runtime_module()
    pid = 71357
    record = {
        "version": 1,
        "pid": pid,
        "started_at": "Fri Sep 19 21:54:00 2026",
        "process_command": "fixture process",
        "cwd": str(tmp_path.resolve()),
    }
    record_path = tmp_path / "api.json"
    record_path.write_text("stale metadata\n", encoding="utf-8")
    checks = 0
    proc_cwd = runtime.Path(f"/proc/{pid}/cwd")
    original_exists = runtime.Path.exists

    def fake_kill(received_pid: int, received_signal: int) -> None:
        nonlocal checks
        assert received_pid == pid
        assert received_signal == 0
        checks += 1
        if checks == 2:
            raise ProcessLookupError

    def fake_run(command, **_kwargs):
        if command[0] == "/bin/ps":
            value = record["started_at"] if command[-1] == "lstart=" else record["process_command"]
            return subprocess.CompletedProcess(command, 0, f"{value}\n", "")
        assert command[0] == "/usr/sbin/lsof"
        return subprocess.CompletedProcess(command, 1, "", "")

    def fake_exists(path: Path) -> bool:
        return False if path == proc_cwd else original_exists(path)

    monkeypatch.setattr(runtime.os, "kill", fake_kill)
    monkeypatch.setattr(runtime.subprocess, "run", fake_run)
    monkeypatch.setattr(runtime.Path, "exists", fake_exists)

    runtime._wait_for_stop(record_path, record)

    assert checks == 2
    assert not record_path.exists()


def test_runtime_manager_refuses_to_signal_when_cwd_lookup_cannot_verify_a_live_pid(
    tmp_path, monkeypatch
) -> None:
    """A still-present PID may have been reused, so a failed cwd lookup stays fail-closed."""

    runtime = _runtime_module()
    pid = 71358
    record = {
        "version": 1,
        "pid": pid,
        "started_at": "Fri Sep 19 21:54:00 2026",
        "process_command": "fixture process",
        "cwd": str(tmp_path.resolve()),
    }
    signals: list[int] = []
    proc_cwd = runtime.Path(f"/proc/{pid}/cwd")
    original_exists = runtime.Path.exists

    def fake_kill(received_pid: int, received_signal: int) -> None:
        assert received_pid == pid
        signals.append(received_signal)
        if received_signal != 0:
            raise AssertionError("the runtime manager must not signal an unverified PID")

    def fake_run(command, **_kwargs):
        if command[0] == "/bin/ps":
            value = record["started_at"] if command[-1] == "lstart=" else record["process_command"]
            return subprocess.CompletedProcess(command, 0, f"{value}\n", "")
        assert command[0] == "/usr/sbin/lsof"
        return subprocess.CompletedProcess(command, 1, "", "")

    def fake_exists(path: Path) -> bool:
        return False if path == proc_cwd else original_exists(path)

    monkeypatch.setattr(runtime.os, "kill", fake_kill)
    monkeypatch.setattr(runtime.subprocess, "run", fake_run)
    monkeypatch.setattr(runtime.Path, "exists", fake_exists)

    with pytest.raises(runtime.RuntimeErrorSafe, match="working directory"):
        runtime._stop_identity(tmp_path / "api.json", record)

    assert signals == [0, 0]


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


def _write_handshake_reader(tmp_path: Path) -> Path:
    reader = tmp_path / "read-operation-handshake.py"
    reader.write_text(
        "import os\n"
        "token = os.read(9, 4096).decode('utf-8').strip()\n"
        "assert token == os.environ['FIELDWORK_OPERATION_LOCK_TOKEN']\n"
        "os.close(9)\n",
        encoding="utf-8",
    )
    return reader


def _run_handshake_with_descriptor_setup(
    *, setup: str, lock_dir: Path, reader: Path
) -> subprocess.CompletedProcess[str]:
    """Run the helper from a fresh shell with a deliberate inherited-FD layout."""

    return subprocess.run(
        [
            "/bin/bash",
            "-c",
            setup + 'exec "$@"',
            "runtime-handshake-layout",
            sys.executable,
            str(RUNTIME_HELPER),
            "with-operation-lock",
            "--lock-dir",
            str(lock_dir),
            "--",
            sys.executable,
            str(reader),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_runtime_operation_handshake_tolerates_inherited_descriptor_layouts(
    tmp_path,
) -> None:
    """A valid caller FD layout must not replace the pipe writer with its reader."""

    reader = _write_handshake_reader(tmp_path)
    layouts = {
        "usual": "",
        "inherited-3-through-6": "exec 3</dev/null 4</dev/null 5</dev/null 6</dev/null; ",
        "preoccupied-9": "exec 9</dev/null; ",
    }
    for label, setup in layouts.items():
        result = _run_handshake_with_descriptor_setup(
            setup=setup, lock_dir=tmp_path / label, reader=reader
        )
        assert result.returncode == 0, result.stderr
        assert "Bad file descriptor" not in result.stderr


def test_runtime_operation_handshake_restores_a_preexisting_descriptor(tmp_path) -> None:
    """The wrapper must leave an inherited descriptor 9 usable after the child exits."""

    probe = tmp_path / "handshake-restoration-probe.py"
    result_path = tmp_path / "handshake-restoration.json"
    sentinel_path = tmp_path / "preexisting-fd9-sentinel"
    sentinel_path.write_text("prior descriptor contents\n", encoding="utf-8")
    probe.write_text(
        dedent(
            """\
            import importlib.util
            import json
            import os
            from pathlib import Path
            import sys

            runtime_path = Path(sys.argv[1])
            output = Path(sys.argv[2])
            sentinel_path = Path(sys.argv[3])
            spec = importlib.util.spec_from_file_location(
                'handshake_restoration_runtime', runtime_path
            )
            runtime = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = runtime
            spec.loader.exec_module(runtime)
            sentinel = os.open(sentinel_path, os.O_RDONLY)
            os.dup2(sentinel, 9, inheritable=True)
            if sentinel != 9:
                os.close(sentinel)
            before = os.fstat(9)
            before_inheritable = os.get_inheritable(9)
            code = runtime._run_locked_operation_command([
                sys.executable, '-c',
                "import os; token = os.read(9, 4096).decode().strip(); "
                "assert token == os.environ['FIELDWORK_OPERATION_LOCK_TOKEN']; "
                "os.close(9)",
            ])
            after = os.fstat(9)
            after_inheritable = os.get_inheritable(9)
            output.write_text(json.dumps({
                'returncode': code,
                'same_descriptor_identity': (
                    before.st_dev, before.st_ino
                ) == (after.st_dev, after.st_ino),
                'same_inheritable_state': before_inheritable == after_inheritable,
                'restored_contents': os.read(9, 4096).decode('utf-8'),
            }) + '\\n')
            os.close(9)
            raise SystemExit(code)
            """
        ),
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            str(probe),
            str(RUNTIME_HELPER),
            str(result_path),
            str(sentinel_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result_path.read_text()) == {
        "returncode": 0,
        "restored_contents": "prior descriptor contents\n",
        "same_descriptor_identity": True,
        "same_inheritable_state": True,
    }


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
