#!/usr/bin/env python3
"""Start and stop only Fieldwork processes whose recorded identity still matches.

The native launcher uses this intentionally dependency-free helper for API,
worker, and web processes. It records the operating-system start time, full
process command, and working directory after launch. A later stop validates all
three before sending a signal, so a stale PID or an unrelated listener can
never become a stop target.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

_SERVICE_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_METADATA_VERSION = 1
_STOP_TIMEOUT_SECONDS = 15.0
_KILL_TIMEOUT_SECONDS = 3.0


class RuntimeErrorSafe(RuntimeError):
    """An operational error whose message deliberately excludes process arguments."""


class MissingProcess(RuntimeErrorSafe):
    """The recorded PID no longer exists, so it can be forgotten without signalling."""


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    started_at: str
    process_command: str
    cwd: str


def _absolute_lexical_path(raw_path: str) -> Path:
    """Make a path absolute without resolving a symbolic link in its ancestry."""

    return Path(os.path.abspath(os.path.expanduser(raw_path)))


def _reject_symlink_components(path: Path, *, label: str) -> None:
    """Reject an existing symbolic link before any caller creates or chmods a path.

    ``Path.resolve()`` is deliberately not used here: it erases the evidence that
    an operator supplied a path through a symbolic link and can direct a chmod or
    mkdir into an unrelated directory.
    """

    if not path.is_absolute():
        raise RuntimeErrorSafe(f"{label} must be an absolute path")
    current = Path(path.anchor)
    for component in path.parts[1:]:
        current /= component
        try:
            path_status = current.lstat()
        except FileNotFoundError:
            # Descendants cannot exist until this missing component exists.
            break
        except OSError as error:
            raise RuntimeErrorSafe(f"cannot inspect {label}") from error
        if stat.S_ISLNK(path_status.st_mode):
            raise RuntimeErrorSafe(f"{label} must not contain a symbolic link")


def _validate_service_name(name: str) -> str:
    if not _SERVICE_NAME.fullmatch(name):
        raise RuntimeErrorSafe(
            "service name must contain only lowercase letters, digits, '_' or '-'"
        )
    return name


def _private_directory(raw_path: str) -> Path:
    path = _absolute_lexical_path(raw_path)
    _reject_symlink_components(path, label="runtime metadata directory")
    try:
        path_status = path.lstat()
    except FileNotFoundError:
        try:
            path.mkdir(parents=True, mode=0o700)
        except OSError as error:
            raise RuntimeErrorSafe("runtime metadata directory cannot be created") from error
        _reject_symlink_components(path, label="runtime metadata directory")
        try:
            path_status = path.lstat()
        except OSError as error:
            raise RuntimeErrorSafe("cannot inspect runtime metadata directory") from error
    except OSError as error:
        raise RuntimeErrorSafe("cannot inspect runtime metadata directory") from error
    if not stat.S_ISDIR(path_status.st_mode):
        raise RuntimeErrorSafe("runtime metadata directory is not a directory")
    try:
        path.chmod(0o700)
    except OSError as error:
        raise RuntimeErrorSafe("runtime metadata directory cannot be made private") from error
    return path


def _private_log_path(raw_path: str) -> Path:
    path = _absolute_lexical_path(raw_path)
    if not path.name:
        raise RuntimeErrorSafe("runtime log path is invalid")
    parent = _private_directory(str(path.parent))
    path = parent / path.name
    _reject_symlink_components(path, label="runtime log path")
    try:
        path_status = path.lstat()
    except FileNotFoundError:
        return path
    except OSError as error:
        raise RuntimeErrorSafe("cannot inspect runtime log path") from error
    if stat.S_ISLNK(path_status.st_mode) or not stat.S_ISREG(path_status.st_mode):
        raise RuntimeErrorSafe("runtime log path is not a regular file")
    return path


def _metadata_path(metadata_dir: Path, name: str) -> Path:
    return metadata_dir / f"{_validate_service_name(name)}.json"


def _read_ps_value(pid: int, field: str) -> str:
    try:
        result = subprocess.run(
            ["/bin/ps", "-ww", "-p", str(pid), "-o", f"{field}="],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        raise RuntimeErrorSafe("cannot inspect the recorded process") from error
    value = result.stdout.strip()
    if result.returncode != 0 or not value:
        raise MissingProcess("recorded process no longer exists")
    return value


def _process_cwd(pid: int) -> str:
    proc_cwd = Path(f"/proc/{pid}/cwd")
    if proc_cwd.exists():
        try:
            return str(proc_cwd.resolve())
        except OSError as error:
            raise MissingProcess("recorded process no longer exists") from error

    try:
        result = subprocess.run(
            ["/usr/sbin/lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        raise RuntimeErrorSafe(
            "cannot inspect the recorded process working directory"
        ) from error
    if result.returncode != 0:
        raise RuntimeErrorSafe("cannot inspect the recorded process working directory")
    for line in result.stdout.splitlines():
        if line.startswith("n") and len(line) > 1:
            return str(Path(line[1:]).resolve())
    raise RuntimeErrorSafe("cannot inspect the recorded process working directory")


def _identity(pid: int) -> ProcessIdentity:
    if pid <= 0:
        raise RuntimeErrorSafe("recorded process identity is invalid")
    try:
        os.kill(pid, 0)
    except ProcessLookupError as error:
        raise MissingProcess("recorded process no longer exists") from error
    except PermissionError as error:
        raise RuntimeErrorSafe("cannot inspect the recorded process") from error
    return ProcessIdentity(
        pid=pid,
        started_at=_read_ps_value(pid, "lstart"),
        process_command=_read_ps_value(pid, "command"),
        cwd=_process_cwd(pid),
    )


def _atomic_json(path: Path, payload: dict[str, object]) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent
    )
    temporary_path = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _load_record(path: Path) -> dict[str, object]:
    try:
        status = path.lstat()
    except FileNotFoundError as error:
        raise MissingProcess("no recorded process exists") from error
    if path.is_symlink() or not path.is_file() or status.st_mode & 0o077:
        raise RuntimeErrorSafe("runtime metadata is not a private regular file")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RuntimeErrorSafe("runtime metadata cannot be read") from error
    if not isinstance(value, dict):
        raise RuntimeErrorSafe("runtime metadata is invalid")
    return value


def _record_identity(record: dict[str, object]) -> ProcessIdentity:
    fields = ("pid", "started_at", "process_command", "cwd")
    if record.get("version") != _METADATA_VERSION or any(
        field not in record for field in fields
    ):
        raise RuntimeErrorSafe("runtime metadata is invalid")
    pid = record["pid"]
    started_at = record["started_at"]
    process_command = record["process_command"]
    cwd = record["cwd"]
    if not isinstance(pid, int) or not all(
        isinstance(value, str) for value in (started_at, process_command, cwd)
    ):
        raise RuntimeErrorSafe("runtime metadata is invalid")
    return ProcessIdentity(
        pid=pid, started_at=started_at, process_command=process_command, cwd=cwd
    )


def _matching_identity(record: dict[str, object]) -> ProcessIdentity:
    expected = _record_identity(record)
    actual = _identity(expected.pid)
    if (
        actual.started_at != expected.started_at
        or actual.process_command != expected.process_command
        or actual.cwd != str(Path(expected.cwd).resolve())
    ):
        raise RuntimeErrorSafe("recorded process identity does not match")
    _matching_data_directory(record, actual.pid)
    return actual


def _matching_data_directory(record: dict[str, object], pid: int) -> None:
    """Tie PostgreSQL's postmaster PID file to its recorded private data directory."""

    value = record.get("data_directory")
    if value is None:
        return
    if not isinstance(value, str):
        raise RuntimeErrorSafe("runtime metadata is invalid")
    data_directory = _absolute_lexical_path(value)
    _reject_symlink_components(data_directory, label="recorded process data directory")
    try:
        directory_status = data_directory.lstat()
    except OSError as error:
        raise RuntimeErrorSafe("recorded process data directory does not match") from error
    if not stat.S_ISDIR(directory_status.st_mode):
        raise RuntimeErrorSafe("recorded process data directory does not match")
    pid_file = data_directory / "postmaster.pid"
    try:
        status = pid_file.lstat()
        lines = pid_file.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as error:
        raise RuntimeErrorSafe(
            "recorded process data directory does not match"
        ) from error
    if pid_file.is_symlink() or not stat.S_ISREG(status.st_mode) or len(lines) < 2:
        raise RuntimeErrorSafe("recorded process data directory does not match")
    if lines[0].strip() != str(pid) or _absolute_lexical_path(lines[1]) != data_directory:
        raise RuntimeErrorSafe("recorded process data directory does not match")


def _write_record(
    path: Path,
    *,
    name: str,
    identity: ProcessIdentity,
    command: Sequence[str],
    data_directory: str | None = None,
) -> None:
    payload: dict[str, object] = {
        "version": _METADATA_VERSION,
        "name": _validate_service_name(name),
        "pid": identity.pid,
        "started_at": identity.started_at,
        "process_command": identity.process_command,
        "cwd": identity.cwd,
        "command": list(command),
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    if data_directory is not None:
        safe_data_directory = _absolute_lexical_path(data_directory)
        _reject_symlink_components(
            safe_data_directory, label="recorded process data directory"
        )
        payload["data_directory"] = str(safe_data_directory)
    _atomic_json(path, payload)


def _forget_if_dead(path: Path) -> bool:
    try:
        record = _load_record(path)
        _matching_identity(record)
    except MissingProcess:
        path.unlink(missing_ok=True)
        return True
    return False


def _wait_for_stop(path: Path, record: dict[str, object]) -> None:
    deadline = time.monotonic() + _STOP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            _matching_identity(record)
        except MissingProcess:
            path.unlink(missing_ok=True)
            return
        time.sleep(0.05)

    # SIGKILL is allowed only after repeating every identity check immediately
    # before it, never because a port or bare stale PID happened to be present.
    identity = _matching_identity(record)
    os.kill(identity.pid, signal.SIGKILL)
    deadline = time.monotonic() + _KILL_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            _matching_identity(record)
        except MissingProcess:
            path.unlink(missing_ok=True)
            return
        time.sleep(0.05)
    raise RuntimeErrorSafe("recorded process did not stop after an owned signal")


def _stop_identity(path: Path, record: dict[str, object]) -> None:
    identity = _matching_identity(record)
    os.kill(identity.pid, signal.SIGTERM)
    _wait_for_stop(path, record)


def start(args: argparse.Namespace) -> int:
    metadata_dir = _private_directory(args.metadata_dir)
    path = _metadata_path(metadata_dir, args.name)
    if path.exists():
        try:
            _matching_identity(_load_record(path))
        except MissingProcess:
            path.unlink(missing_ok=True)
        else:
            print(f"{args.name}: already running")
            return 0

    cwd = Path(args.cwd).resolve()
    if not cwd.is_dir():
        raise RuntimeErrorSafe("requested working directory does not exist")
    log_path = _private_log_path(args.log)
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        raise RuntimeErrorSafe("a service command is required")
    log_flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        log_flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(log_path, log_flags, 0o600)
    except OSError as error:
        raise RuntimeErrorSafe("runtime log path cannot be opened safely") from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise RuntimeErrorSafe("runtime log path is not a regular file")
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as log_handle:
            descriptor = -1
            child = subprocess.Popen(
                command,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    time.sleep(0.05)
    if child.poll() is not None:
        raise RuntimeErrorSafe("service exited before its identity could be recorded")
    try:
        identity = _identity(child.pid)
        _write_record(path, name=args.name, identity=identity, command=command)
    except Exception:
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)
        raise
    print(f"{args.name}: started (pid {child.pid})")
    return 0


def status(args: argparse.Namespace) -> int:
    metadata_dir = _private_directory(args.metadata_dir)
    path = _metadata_path(metadata_dir, args.name)
    try:
        identity = _matching_identity(_load_record(path))
    except MissingProcess:
        print(f"{args.name}: stopped")
        return 3
    print(f"{args.name}: running (pid {identity.pid})")
    return 0


def stop(args: argparse.Namespace) -> int:
    metadata_dir = _private_directory(args.metadata_dir)
    path = _metadata_path(metadata_dir, args.name)
    try:
        record = _load_record(path)
        _stop_identity(path, record)
    except MissingProcess:
        path.unlink(missing_ok=True)
        print(f"{args.name}: already stopped")
        return 0
    print(f"{args.name}: stopped")
    return 0


def forget_dead(args: argparse.Namespace) -> int:
    """Remove only metadata whose recorded PID has been confirmed absent."""

    metadata_dir = _private_directory(args.metadata_dir)
    path = _metadata_path(metadata_dir, args.name)
    try:
        _matching_identity(_load_record(path))
    except MissingProcess:
        path.unlink(missing_ok=True)
        print(f"{args.name}: no running recorded process")
        return 0
    raise RuntimeErrorSafe("refusing to forget metadata for a running process")


def stop_many(args: argparse.Namespace) -> int:
    metadata_dir = _private_directory(args.metadata_dir)
    paths_and_records: list[tuple[str, Path, dict[str, object]]] = []
    for name in args.name:
        path = _metadata_path(metadata_dir, name)
        try:
            record = _load_record(path)
            _matching_identity(record)
        except MissingProcess:
            path.unlink(missing_ok=True)
            continue
        paths_and_records.append((name, path, record))

    # Validate the whole group before the first signal so backup quiescing
    # cannot partly stop a service and then discover an unsafe second target.
    for _, _, record in paths_and_records:
        _matching_identity(record)
    for _, _, record in paths_and_records:
        os.kill(_matching_identity(record).pid, signal.SIGTERM)
    for name, path, record in paths_and_records:
        _wait_for_stop(path, record)
        print(f"{name}: stopped")
    return 0


def record_existing(args: argparse.Namespace) -> int:
    metadata_dir = _private_directory(args.metadata_dir)
    path = _metadata_path(metadata_dir, args.name)
    if path.exists():
        raise RuntimeErrorSafe("a runtime metadata record already exists")
    expected_cwd = str(Path(args.cwd).resolve())
    identity = _identity(args.pid)
    if identity.cwd != expected_cwd:
        raise RuntimeErrorSafe("recorded process working directory does not match")
    _write_record(
        path,
        name=args.name,
        identity=identity,
        command=[identity.process_command],
        data_directory=args.data_directory,
    )
    print(f"{args.name}: recorded (pid {identity.pid})")
    return 0


def assert_loopback_port(args: argparse.Namespace) -> int:
    """Fail closed unless a TCP port can be bound on the requested loopback host."""

    try:
        address = ipaddress.ip_address(args.host)
    except ValueError as error:
        raise RuntimeErrorSafe("configured host is not a loopback address") from error
    if not address.is_loopback:
        raise RuntimeErrorSafe("configured host is not a loopback address")
    if not 1024 <= args.port <= 65535:
        raise RuntimeErrorSafe("configured loopback port is invalid")

    family = socket.AF_INET if address.version == 4 else socket.AF_INET6
    try:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            probe.bind((args.host, args.port))
    except OSError as error:
        raise RuntimeErrorSafe("configured loopback port is unavailable") from error
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fieldwork owned-process runtime helper"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    start_parser = commands.add_parser(
        "start", help="start and record an owned process"
    )
    start_parser.add_argument("--metadata-dir", required=True)
    start_parser.add_argument("--name", required=True)
    start_parser.add_argument("--cwd", required=True)
    start_parser.add_argument("--log", required=True)
    start_parser.add_argument("command", nargs=argparse.REMAINDER)
    start_parser.set_defaults(handler=start)

    status_parser = commands.add_parser(
        "status", help="validate and report one process"
    )
    status_parser.add_argument("--metadata-dir", required=True)
    status_parser.add_argument("--name", required=True)
    status_parser.set_defaults(handler=status)

    stop_parser = commands.add_parser("stop", help="stop one matching owned process")
    stop_parser.add_argument("--metadata-dir", required=True)
    stop_parser.add_argument("--name", required=True)
    stop_parser.set_defaults(handler=stop)

    forget_parser = commands.add_parser(
        "forget-dead", help="remove metadata only after PID absence"
    )
    forget_parser.add_argument("--metadata-dir", required=True)
    forget_parser.add_argument("--name", required=True)
    forget_parser.set_defaults(handler=forget_dead)

    stop_many_parser = commands.add_parser(
        "stop-many", help="quiesce matching owned processes"
    )
    stop_many_parser.add_argument("--metadata-dir", required=True)
    stop_many_parser.add_argument("--name", action="append", required=True)
    stop_many_parser.set_defaults(handler=stop_many)

    existing_parser = commands.add_parser(
        "record-existing", help="record an already-owned process"
    )
    existing_parser.add_argument("--metadata-dir", required=True)
    existing_parser.add_argument("--name", required=True)
    existing_parser.add_argument("--pid", type=int, required=True)
    existing_parser.add_argument("--cwd", required=True)
    existing_parser.add_argument("--data-directory")
    existing_parser.set_defaults(handler=record_existing)

    port_parser = commands.add_parser(
        "assert-loopback-port", help="refuse an occupied loopback TCP port"
    )
    port_parser.add_argument("--host", required=True)
    port_parser.add_argument("--port", type=int, required=True)
    port_parser.set_defaults(handler=assert_loopback_port)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.handler(args)
    except RuntimeErrorSafe as error:
        print(f"runtime: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
