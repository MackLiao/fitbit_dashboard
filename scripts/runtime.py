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
import errno
import fcntl
import ipaddress
import json
import os
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

_SERVICE_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_METADATA_VERSION = 1
_STOP_TIMEOUT_SECONDS = 15.0
_KILL_TIMEOUT_SECONDS = 3.0
_OPERATION_HANDSHAKE_FD = 9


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
        except FileExistsError:
            # Another owned invocation may have created the directory after our
            # initial lstat. Re-inspect it below instead of treating that safe
            # race as a reason to bypass lifecycle serialization.
            pass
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


def _existing_private_directory(raw_path: str) -> Path:
    """Read an existing private metadata directory without changing it."""

    path = _absolute_lexical_path(raw_path)
    _reject_symlink_components(path, label="runtime metadata directory")
    try:
        path_status = path.lstat()
    except FileNotFoundError as error:
        raise MissingProcess("no recorded process exists") from error
    except OSError as error:
        raise RuntimeErrorSafe("cannot inspect runtime metadata directory") from error
    if not stat.S_ISDIR(path_status.st_mode):
        raise RuntimeErrorSafe("runtime metadata directory is not a directory")
    if path_status.st_mode & 0o077:
        raise RuntimeErrorSafe("runtime metadata directory is not private")
    return path


def _assert_locked_directory_matches(
    descriptor: int, path: Path, *, label: str
) -> None:
    """Reject a path replacement instead of locking one directory and using another."""

    try:
        opened_status = os.fstat(descriptor)
        path_status = path.lstat()
    except OSError as error:
        raise RuntimeErrorSafe(f"cannot inspect {label}") from error
    if (
        not stat.S_ISDIR(opened_status.st_mode)
        or not stat.S_ISDIR(path_status.st_mode)
        or stat.S_ISLNK(path_status.st_mode)
        or (opened_status.st_dev, opened_status.st_ino)
        != (path_status.st_dev, path_status.st_ino)
    ):
        raise RuntimeErrorSafe(f"{label} changed while it was being locked")


@contextmanager
def _exclusive_private_directory_lock(raw_path: str, *, label: str) -> Iterator[Path]:
    """Hold an advisory lock on a checked private directory inode.

    The directory itself is the lock object: it cannot leave behind a stale lock
    file, and the descriptor/inode checks reject a replacement between path
    validation and lock acquisition. Every Fieldwork lifecycle writer uses this
    same lock for one metadata or runtime directory.
    """

    path = _private_directory(raw_path)
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise RuntimeErrorSafe(f"cannot open {label} safely") from error
    try:
        os.set_inheritable(descriptor, False)
        _assert_locked_directory_matches(descriptor, path, label=label)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        except OSError as error:
            raise RuntimeErrorSafe(f"cannot lock {label}") from error
        _assert_locked_directory_matches(descriptor, path, label=label)
        yield path
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(descriptor)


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


def _raise_cwd_lookup_failure(pid: int, cause: OSError | None = None) -> None:
    """Treat only a confirmed post-inspection exit as a missing recorded process."""

    try:
        os.kill(pid, 0)
    except ProcessLookupError as error:
        raise MissingProcess("recorded process no longer exists") from error
    except OSError as error:
        raise RuntimeErrorSafe("cannot inspect the recorded process working directory") from error
    if cause is not None:
        raise RuntimeErrorSafe("cannot inspect the recorded process working directory") from cause
    raise RuntimeErrorSafe("cannot inspect the recorded process working directory")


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
        _raise_cwd_lookup_failure(pid, error)
    if result.returncode != 0:
        _raise_cwd_lookup_failure(pid)
    for line in result.stdout.splitlines():
        if line.startswith("n") and len(line) > 1:
            return str(Path(line[1:]).resolve())
    _raise_cwd_lookup_failure(pid)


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
    with _exclusive_private_directory_lock(
        args.metadata_dir, label="runtime metadata directory"
    ) as metadata_dir:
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
    try:
        metadata_dir = _existing_private_directory(args.metadata_dir)
        path = _metadata_path(metadata_dir, args.name)
        identity = _matching_identity(_load_record(path))
    except MissingProcess:
        print(f"{args.name}: stopped")
        return 3
    print(f"{args.name}: running (pid {identity.pid})")
    return 0


def stop(args: argparse.Namespace) -> int:
    with _exclusive_private_directory_lock(
        args.metadata_dir, label="runtime metadata directory"
    ) as metadata_dir:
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

    with _exclusive_private_directory_lock(
        args.metadata_dir, label="runtime metadata directory"
    ) as metadata_dir:
        path = _metadata_path(metadata_dir, args.name)
        try:
            _matching_identity(_load_record(path))
        except MissingProcess:
            path.unlink(missing_ok=True)
            print(f"{args.name}: no running recorded process")
            return 0
        raise RuntimeErrorSafe("refusing to forget metadata for a running process")


def stop_many(args: argparse.Namespace) -> int:
    with _exclusive_private_directory_lock(
        args.metadata_dir, label="runtime metadata directory"
    ) as metadata_dir:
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
    with _exclusive_private_directory_lock(
        args.metadata_dir, label="runtime metadata directory"
    ) as metadata_dir:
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


def _terminate_locked_command(child: subprocess.Popen[object]) -> None:
    """Stop and reap the operation command before an operation lock is released."""

    if child.poll() is not None:
        return
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        child.wait(timeout=_KILL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        child.wait(timeout=_KILL_TIMEOUT_SECONDS)


def _run_locked_operation_command(command: Sequence[str]) -> int:
    """Run one native mutation while retaining the lock only in this wrapper.

    The child gets a one-use pipe token so it can prove that it was launched by
    this wrapper, then closes that descriptor before it can launch a long-lived
    process. The directory-lock descriptor is never inherited by the child.
    SIGINT and SIGTERM are deferred until the child has completed and been
    reaped, which prevents an interruption from cutting service admission
    between process launch and metadata publication.
    """

    reader = -1
    writer = -1
    saved_descriptor: int | None = None
    saved_descriptor_inheritable: bool | None = None
    handshake_descriptor_installed = False
    child: subprocess.Popen[object] | None = None
    interrupted_signal: int | None = None
    previous_handlers: dict[int, signal.Handlers] = {}

    def forward_interruption(signum: int, _frame: object) -> None:
        nonlocal interrupted_signal
        interrupted_signal = signum

    try:
        # Save an inherited descriptor before creating the pipe. Otherwise a
        # pipe allocated as (reader=8, writer=9) makes the writer look like a
        # pre-existing handshake descriptor, and moving the reader onto 9
        # closes that writer before the token is sent.
        try:
            saved_descriptor = os.dup(_OPERATION_HANDSHAKE_FD)
        except OSError as error:
            if error.errno != errno.EBADF:
                raise RuntimeErrorSafe(
                    "cannot prepare native operation handshake"
                ) from error
        else:
            try:
                saved_descriptor_inheritable = os.get_inheritable(
                    _OPERATION_HANDSHAKE_FD
                )
            except OSError as error:
                os.close(saved_descriptor)
                saved_descriptor = None
                raise RuntimeErrorSafe(
                    "cannot prepare native operation handshake"
                ) from error
        reader, writer = os.pipe()
        if reader == _OPERATION_HANDSHAKE_FD:
            os.set_inheritable(reader, True)
            handshake_descriptor_installed = True
        else:
            if writer == _OPERATION_HANDSHAKE_FD:
                replacement_writer = os.dup(writer)
                os.close(writer)
                writer = replacement_writer
            os.dup2(reader, _OPERATION_HANDSHAKE_FD, inheritable=True)
            handshake_descriptor_installed = True
            os.close(reader)
            reader = -1
        token = secrets.token_urlsafe(32)
        os.write(writer, f"{token}\n".encode("utf-8"))
        os.close(writer)
        writer = -1
        environment = os.environ.copy()
        environment["FIELDWORK_OPERATION_LOCK_TOKEN"] = token
        for handled_signal in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[handled_signal] = signal.signal(
                handled_signal, forward_interruption
            )
        child = subprocess.Popen(
            command,
            env=environment,
            pass_fds=(_OPERATION_HANDSHAKE_FD,),
            close_fds=True,
            start_new_session=True,
        )
        return_code = child.wait()
        if interrupted_signal is not None:
            return 128 + interrupted_signal
        return return_code
    finally:
        if child is not None:
            _terminate_locked_command(child)
        for handled_signal, previous_handler in previous_handlers.items():
            signal.signal(handled_signal, previous_handler)
        if reader >= 0:
            os.close(reader)
        if writer >= 0:
            os.close(writer)
        if handshake_descriptor_installed:
            try:
                os.close(_OPERATION_HANDSHAKE_FD)
            except OSError:
                pass
        if saved_descriptor is not None:
            try:
                if handshake_descriptor_installed:
                    os.dup2(
                        saved_descriptor,
                        _OPERATION_HANDSHAKE_FD,
                        inheritable=bool(saved_descriptor_inheritable),
                    )
            finally:
                os.close(saved_descriptor)


def with_operation_lock(args: argparse.Namespace) -> int:
    """Serialize one native runtime mutation from preflight through completion."""

    command = list(args.locked_command)
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        raise RuntimeErrorSafe("an operation command is required")
    with _exclusive_private_directory_lock(
        args.lock_dir, label="native operation directory"
    ):
        return _run_locked_operation_command(command)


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

    operation_parser = commands.add_parser(
        "with-operation-lock", help="run one native mutation under its runtime lock"
    )
    operation_parser.add_argument("--lock-dir", required=True)
    operation_parser.add_argument("locked_command", nargs=argparse.REMAINDER)
    operation_parser.set_defaults(handler=with_operation_lock)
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
