#!/usr/bin/env python3
"""Create and validate Fieldwork private-file snapshots and PostgreSQL restores.

Database commands receive host, port, database, and role through libpq
environment variables. Passwords may therefore be supplied through a protected
``PGPASSFILE`` or environment by the caller, never through this utility's
arguments or printed diagnostics.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

BACKUP_FORMAT = "fieldwork-backup/v1"
FILES_FORMAT = "fieldwork-private-files/v1"
EXPECTED_ALEMBIC_REVISION = "20260919_0008"
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DATABASE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
CHUNK_SIZE = 1024 * 1024


class BackupError(RuntimeError):
    """Controlled error which never interpolates connection configuration."""


def _absolute_lexical_path(raw_path: str | Path) -> Path:
    """Make a path absolute without allowing ``resolve()`` to erase a link."""

    return Path(os.path.abspath(os.path.expanduser(os.fspath(raw_path))))


def _reject_symlink_components(path: Path, *, label: str) -> None:
    """Reject existing links before a private-root path is read or created."""

    if not path.is_absolute():
        raise BackupError(f"{label} is invalid")
    current = Path(path.anchor)
    for component in path.parts[1:]:
        current /= component
        try:
            path_status = current.lstat()
        except FileNotFoundError:
            # Descendants cannot exist until this missing component is created.
            break
        except OSError as error:
            raise BackupError(f"{label} cannot be inspected") from error
        if stat.S_ISLNK(path_status.st_mode):
            raise BackupError(f"{label} must not contain a symbolic link")


def _safe_name(value: str, *, label: str) -> str:
    if not NAME_PATTERN.fullmatch(value):
        raise BackupError(f"{label} contains unsupported characters")
    return value


def _safe_database_name(value: str) -> str:
    if not DATABASE_PATTERN.fullmatch(value):
        raise BackupError("database name contains unsupported characters")
    return value


def _private_directory(raw_path: str | Path, *, create: bool) -> Path:
    path = _absolute_lexical_path(raw_path)
    _reject_symlink_components(path, label="private directory")
    try:
        path_status = path.lstat()
    except FileNotFoundError:
        if not create:
            raise BackupError("private directory is missing")
        try:
            path.mkdir(parents=True, mode=0o700)
        except OSError as error:
            raise BackupError("private directory cannot be created") from error
        _reject_symlink_components(path, label="private directory")
        try:
            path_status = path.lstat()
        except OSError as error:
            raise BackupError("private directory cannot be inspected") from error
    except OSError as error:
        raise BackupError("private directory cannot be inspected") from error
    if not stat.S_ISDIR(path_status.st_mode):
        raise BackupError("private directory is not a regular directory")
    mode = stat.S_IMODE(path_status.st_mode)
    if mode & 0o077:
        raise BackupError("private directory permissions grant group or other access")
    return path


def _regular_file(path: Path, *, label: str) -> None:
    try:
        status = path.lstat()
    except FileNotFoundError as error:
        raise BackupError(f"{label} is missing") from error
    if path.is_symlink() or not stat.S_ISREG(status.st_mode):
        raise BackupError(f"{label} is not a regular file")


def _private_mode(path: Path) -> int:
    mode = stat.S_IMODE(path.stat(follow_symlinks=False).st_mode)
    if mode & 0o077:
        raise BackupError("private file permissions grant group or other access")
    return mode


def _relative_path(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\\" in value:
        raise BackupError("inventory path is invalid")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise BackupError("inventory path escapes the private root")
    return path


def _safe_child(root: Path, value: str) -> Path:
    relative = _relative_path(value)
    candidate = root.joinpath(*relative.parts)
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise BackupError("inventory path escapes the private root") from error
    _reject_symlink_components(candidate, label="inventory path")
    return candidate


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    parent = _private_directory(path.parent, create=True)
    path = parent / path.name
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _read_json(path: Path, *, label: str) -> dict[str, Any]:
    _regular_file(path, label=label)
    _private_mode(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BackupError(f"{label} cannot be read") from error
    if not isinstance(value, dict):
        raise BackupError(f"{label} is invalid")
    return value


def _walk_private_files(root: Path) -> Iterable[tuple[str, Path, int]]:
    root = _private_directory(root, create=False)
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(
                os.scandir(current), key=lambda entry: entry.name, reverse=True
            )
        except OSError as error:
            raise BackupError("private files cannot be scanned") from error
        for entry in entries:
            path = Path(entry.path)
            if entry.is_symlink():
                raise BackupError("private storage contains a symbolic link")
            try:
                status = entry.stat(follow_symlinks=False)
            except OSError as error:
                raise BackupError(
                    "private storage entry cannot be inspected"
                ) from error
            if stat.S_ISDIR(status.st_mode):
                _private_mode(path)
                stack.append(path)
                continue
            if not stat.S_ISREG(status.st_mode):
                raise BackupError("private storage contains a non-regular file")
            mode = _private_mode(path)
            relative = path.relative_to(root).as_posix()
            _relative_path(relative)
            yield relative, path, mode


def _validated_inventory(value: dict[str, Any]) -> list[dict[str, Any]]:
    if value.get("format") != FILES_FORMAT or not isinstance(value.get("files"), list):
        raise BackupError("private file inventory is invalid")
    entries: list[dict[str, Any]] = []
    paths: set[str] = set()
    for item in value["files"]:
        if not isinstance(item, dict) or set(item) != {
            "path",
            "sha256",
            "size_bytes",
            "mode",
        }:
            raise BackupError("private file inventory is invalid")
        path = item["path"]
        digest = item["sha256"]
        size_bytes = item["size_bytes"]
        mode = item["mode"]
        _relative_path(path)
        if (
            path in paths
            or not isinstance(digest, str)
            or not SHA256_PATTERN.fullmatch(digest)
        ):
            raise BackupError("private file inventory is invalid")
        if type(size_bytes) is not int or size_bytes < 0 or not isinstance(mode, str):
            raise BackupError("private file inventory is invalid")
        try:
            parsed_mode = int(mode, 8)
        except ValueError as error:
            raise BackupError("private file inventory is invalid") from error
        if parsed_mode & 0o077 or parsed_mode > 0o777:
            raise BackupError("private file inventory is invalid")
        paths.add(path)
        entries.append(
            {"path": path, "sha256": digest, "size_bytes": size_bytes, "mode": mode}
        )
    if [entry["path"] for entry in entries] != sorted(paths):
        raise BackupError("private file inventory is not deterministically ordered")
    return entries


def snapshot_files(
    source: Path, destination: Path, inventory: Path
) -> list[dict[str, Any]]:
    source = _private_directory(source, create=False)
    destination = _absolute_lexical_path(destination)
    inventory = _absolute_lexical_path(inventory)
    _reject_symlink_components(destination, label="snapshot destination")
    _reject_symlink_components(inventory, label="private file inventory")
    if destination.exists() or inventory.exists():
        raise BackupError("snapshot destination already exists")
    _private_directory(destination.parent, create=True)
    _private_directory(inventory.parent, create=True)
    destination.mkdir(mode=0o700)
    copied: list[dict[str, Any]] = []
    for relative, source_file, mode in _walk_private_files(source):
        destination_file = _safe_child(destination, relative)
        _private_directory(destination_file.parent, create=True)
        shutil.copyfile(source_file, destination_file)
        destination_file.chmod(mode)
        digest = _sha256(destination_file)
        copied.append(
            {
                "path": relative,
                "sha256": digest,
                "size_bytes": destination_file.stat().st_size,
                "mode": f"{mode:04o}",
            }
        )
    copied.sort(key=lambda item: item["path"])
    _atomic_json(inventory, {"format": FILES_FORMAT, "files": copied})
    verify_files(destination, inventory)
    return copied


def verify_files(source: Path, inventory_path: Path) -> list[dict[str, Any]]:
    source = _private_directory(source, create=False)
    entries = _validated_inventory(
        _read_json(inventory_path, label="private file inventory")
    )
    expected = {entry["path"]: entry for entry in entries}
    actual = {
        relative: (path, mode) for relative, path, mode in _walk_private_files(source)
    }
    if set(actual) != set(expected):
        raise BackupError("private file inventory does not match snapshot contents")
    for relative, entry in expected.items():
        path, mode = actual[relative]
        if (
            path.stat().st_size != entry["size_bytes"]
            or _sha256(path) != entry["sha256"]
        ):
            raise BackupError("private file digest validation failed")
        if f"{mode:04o}" != entry["mode"]:
            raise BackupError("private file permission validation failed")
    return entries


def _copy_verified_files(
    source: Path, inventory_path: Path, destination: Path
) -> list[dict[str, Any]]:
    entries = verify_files(source, inventory_path)
    if destination.exists():
        raise BackupError("restore storage destination already exists")
    destination.mkdir(parents=True, mode=0o700)
    destination.chmod(0o700)
    for entry in entries:
        source_file = _safe_child(source, entry["path"])
        destination_file = _safe_child(destination, entry["path"])
        _private_directory(destination_file.parent, create=True)
        shutil.copyfile(source_file, destination_file)
        destination_file.chmod(int(entry["mode"], 8))
    verify_files(destination, inventory_path)
    return entries


def _command_environment(
    *, host: str, port: int, database: str, user: str
) -> dict[str, str]:
    environment = os.environ.copy()
    environment.update(
        {"PGHOST": host, "PGPORT": str(port), "PGDATABASE": database, "PGUSER": user}
    )
    return environment


def _run_database_command(
    command: Sequence[str], *, environment: dict[str, str], label: str
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command, check=False, capture_output=True, text=True, env=environment
        )
    except OSError as error:
        raise BackupError(f"{label} could not start") from error
    if result.returncode != 0:
        raise BackupError(f"{label} failed")
    return result


def _schema_revisions(*, psql: str, environment: dict[str, str]) -> list[str]:
    output = _run_database_command(
        [
            psql,
            "-Atq",
            "-c",
            "SELECT version_num FROM alembic_version ORDER BY version_num",
        ],
        environment=environment,
        label="schema revision query",
    ).stdout
    revisions = [line for line in output.splitlines() if line]
    if not revisions:
        raise BackupError("schema revision query returned no revisions")
    return revisions


def _git_revision(repository_root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repository_root), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        raise BackupError("application revision could not be determined") from error
    revision = result.stdout.strip()
    if result.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise BackupError("application revision could not be determined")
    return revision


def _application_revision(repository_root: Path, supplied: str | None) -> str:
    """Use an image-provided immutable revision when its build context lacks .git."""

    if supplied is None:
        return _git_revision(repository_root)
    if not re.fullmatch(r"[0-9a-f]{40}", supplied):
        raise BackupError(
            "application revision must be a 40-character lowercase commit identifier"
        )
    return supplied


def _validate_utc_timestamp(value: object) -> None:
    if not isinstance(value, str):
        raise BackupError("backup manifest is invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise BackupError("backup manifest is invalid") from error
    if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
        raise BackupError("backup manifest is invalid")


def _backup_directory(root: Path, name: str, *, create: bool) -> Path:
    root = _private_directory(root, create=create)
    path = root / _safe_name(name, label="backup name")
    if path.exists() or path.is_symlink():
        raise BackupError("backup destination already exists")
    return path


def create_backup(args: argparse.Namespace) -> int:
    backup_root = _private_directory(args.backup_root, create=True)
    name = _safe_name(args.name, label="backup name")
    backup = backup_root / name
    if backup.exists() or backup.is_symlink():
        raise BackupError("backup destination already exists")
    backup.mkdir(mode=0o700)
    backup.chmod(0o700)
    private_root = _private_directory(args.private_root, create=False)
    repository_root = Path(args.repository_root).resolve()
    if repository_root.is_symlink() or not repository_root.is_dir():
        raise BackupError("repository root is invalid")
    database_name = _safe_database_name(args.database_name)
    application_role = _safe_database_name(args.application_role)
    host = args.host
    port = int(args.port)
    database_environment = _command_environment(
        host=host,
        port=port,
        database=database_name,
        user=application_role,
    )
    schema_revisions = _schema_revisions(
        psql=args.psql, environment=database_environment
    )
    if schema_revisions != [EXPECTED_ALEMBIC_REVISION]:
        raise BackupError("database schema is not at the expected revision")

    dump_path = backup / "database.dump"
    _run_database_command(
        [args.pg_dump, "--format=custom", "--file", str(dump_path)],
        environment=database_environment,
        label="database dump",
    )
    _regular_file(dump_path, label="database dump")
    dump_path.chmod(0o600)
    entries = snapshot_files(
        private_root, backup / "files", backup / "file_inventory.json"
    )
    inventory_path = backup / "file_inventory.json"
    manifest = {
        "format": BACKUP_FORMAT,
        "created_at": datetime.now(UTC).isoformat(),
        "application_revision": _application_revision(
            repository_root, args.application_revision
        ),
        "schema_revisions": schema_revisions,
        "database": {
            "name": database_name,
            "dump": "database.dump",
            "sha256": _sha256(dump_path),
            "size_bytes": dump_path.stat().st_size,
        },
        "private_files": {
            "directory": "files",
            "inventory": "file_inventory.json",
            "inventory_sha256": _sha256(inventory_path),
            "count": len(entries),
        },
    }
    _atomic_json(backup / "manifest.json", manifest)
    print(f"backup: created {name} with {len(entries)} private files")
    return 0


def _validated_manifest(backup: Path) -> dict[str, Any]:
    manifest = _read_json(backup / "manifest.json", label="backup manifest")
    database = manifest.get("database")
    private_files = manifest.get("private_files")
    revisions = manifest.get("schema_revisions")
    if (
        manifest.get("format") != BACKUP_FORMAT
        or not isinstance(manifest.get("created_at"), str)
        or not isinstance(manifest.get("application_revision"), str)
        or not isinstance(database, dict)
        or not isinstance(private_files, dict)
        or not isinstance(revisions, list)
        or not revisions
    ):
        raise BackupError("backup manifest is invalid")
    _validate_utc_timestamp(manifest["created_at"])
    if not re.fullmatch(r"[0-9a-f]{40}", manifest["application_revision"]):
        raise BackupError("backup manifest is invalid")
    if database != {
        "name": database.get("name"),
        "dump": "database.dump",
        "sha256": database.get("sha256"),
        "size_bytes": database.get("size_bytes"),
    }:
        raise BackupError("backup manifest is invalid")
    if private_files != {
        "directory": "files",
        "inventory": "file_inventory.json",
        "inventory_sha256": private_files.get("inventory_sha256"),
        "count": private_files.get("count"),
    }:
        raise BackupError("backup manifest is invalid")
    _safe_database_name(database["name"])
    if not isinstance(database["sha256"], str) or not SHA256_PATTERN.fullmatch(
        database["sha256"]
    ):
        raise BackupError("backup manifest is invalid")
    if type(database["size_bytes"]) is not int or database["size_bytes"] < 0:
        raise BackupError("backup manifest is invalid")
    if not isinstance(
        private_files["inventory_sha256"], str
    ) or not SHA256_PATTERN.fullmatch(private_files["inventory_sha256"]):
        raise BackupError("backup manifest is invalid")
    if type(private_files["count"]) is not int or private_files["count"] < 0:
        raise BackupError("backup manifest is invalid")
    if not all(isinstance(revision, str) and revision for revision in revisions):
        raise BackupError("backup manifest is invalid")
    return manifest


def verify_backup(backup: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    backup = _private_directory(backup, create=False)
    manifest = _validated_manifest(backup)
    dump_path = backup / "database.dump"
    _regular_file(dump_path, label="database dump")
    _private_mode(dump_path)
    database = manifest["database"]
    if (
        dump_path.stat().st_size != database["size_bytes"]
        or _sha256(dump_path) != database["sha256"]
    ):
        raise BackupError("database dump digest validation failed")
    inventory_path = backup / "file_inventory.json"
    _regular_file(inventory_path, label="private file inventory")
    if _sha256(inventory_path) != manifest["private_files"]["inventory_sha256"]:
        raise BackupError("private file inventory digest validation failed")
    entries = verify_files(backup / "files", inventory_path)
    if len(entries) != manifest["private_files"]["count"]:
        raise BackupError("private file inventory count validation failed")
    return manifest, entries


def _database_exists(
    *, psql: str, environment: dict[str, str], database_name: str
) -> bool:
    output = _run_database_command(
        [
            psql,
            "-Atq",
            "-c",
            f"SELECT 1 FROM pg_database WHERE datname = '{database_name}'",
        ],
        environment=environment,
        label="database existence query",
    ).stdout.strip()
    return output == "1"


def _validate_referenced_files(
    *, psql: str, environment: dict[str, str], private_root: Path
) -> int:
    query = """
SELECT 'raw', relative_path, content_digest, NULL::text FROM raw_contributions
UNION ALL
SELECT 'partition', relative_path, content_digest, NULL::text FROM dataset_partitions
UNION ALL
SELECT 'source_snapshot', relative_path, content_digest, NULL::text FROM source_observation_snapshots
UNION ALL
SELECT 'export', artifact_relative_path, artifact_digest, artifact_size_bytes::text
  FROM export_jobs WHERE artifact_relative_path IS NOT NULL
ORDER BY 1, 2
"""
    output = _run_database_command(
        [psql, "-Atq", "-F", "\t", "-c", query],
        environment=environment,
        label="restored private reference query",
    ).stdout
    count = 0
    for line in output.splitlines():
        values = line.split("\t")
        if len(values) != 4:
            raise BackupError("restored private reference query is invalid")
        _, relative, digest, size = values
        if not SHA256_PATTERN.fullmatch(digest):
            raise BackupError("restored private reference digest is invalid")
        path = _safe_child(private_root, relative)
        _regular_file(path, label="restored referenced private file")
        if _sha256(path) != digest:
            raise BackupError(
                "restored referenced private file digest validation failed"
            )
        if size:
            try:
                expected_size = int(size)
            except ValueError as error:
                raise BackupError("restored export size is invalid") from error
            if path.stat().st_size != expected_size:
                raise BackupError("restored export size validation failed")
        count += 1
    return count


def restore_backup(args: argparse.Namespace) -> int:
    backup_root = _private_directory(args.backup_root, create=False)
    backup = backup_root / _safe_name(args.backup_name, label="backup name")
    if backup.is_symlink() or not backup.is_dir():
        raise BackupError("requested backup is missing")
    # Every backup hash is verified before either a database or a storage path is created.
    manifest, _ = verify_backup(backup)
    if manifest["schema_revisions"] != [EXPECTED_ALEMBIC_REVISION]:
        raise BackupError("backup schema revision is not supported for restore")

    database_name = _safe_database_name(args.database_name)
    if not database_name.startswith("fitbit_restore_"):
        raise BackupError("restore database name must begin with fitbit_restore_")
    storage_name = _safe_name(args.storage_name, label="restore storage name")
    restore_root = _private_directory(args.restore_root, create=True)
    storage_root = restore_root / storage_name
    if storage_root.exists() or storage_root.is_symlink():
        raise BackupError("restore storage destination already exists")

    owner = _safe_database_name(args.owner)
    application_role = _safe_database_name(args.application_role)
    owner_environment = _command_environment(
        host=args.host,
        port=int(args.port),
        database="postgres",
        user=owner,
    )
    if _database_exists(
        psql=args.psql, environment=owner_environment, database_name=database_name
    ):
        raise BackupError("restore database already exists")
    _run_database_command(
        [args.createdb, "--template=template0", "-O", application_role, database_name],
        environment=owner_environment,
        label="restore database creation",
    )

    application_environment = _command_environment(
        host=args.host,
        port=int(args.port),
        database=database_name,
        user=application_role,
    )
    _run_database_command(
        [
            args.pg_restore,
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
            f"--dbname={database_name}",
            str(backup / "database.dump"),
        ],
        environment=application_environment,
        label="database restore",
    )
    restored_revisions = _schema_revisions(
        psql=args.psql, environment=application_environment
    )
    if restored_revisions != [EXPECTED_ALEMBIC_REVISION]:
        raise BackupError("restored schema revision does not match backup")

    storage_root.mkdir(mode=0o700)
    storage_root.chmod(0o700)
    private_root = storage_root / "private-data"
    _copy_verified_files(backup / "files", backup / "file_inventory.json", private_root)
    reference_count = _validate_referenced_files(
        psql=args.psql,
        environment=application_environment,
        private_root=private_root,
    )
    print(
        f"restore: database {database_name} and storage {storage_name} restored; "
        f"validated {reference_count} referenced private files"
    )
    return 0


def snapshot_files_command(args: argparse.Namespace) -> int:
    entries = snapshot_files(
        Path(args.source), Path(args.destination), Path(args.inventory)
    )
    print(f"snapshot: copied {len(entries)} private files")
    return 0


def verify_files_command(args: argparse.Namespace) -> int:
    entries = verify_files(Path(args.source), Path(args.inventory))
    print(f"verify: validated {len(entries)} private files")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fieldwork private backup and restore helper"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    snapshot = commands.add_parser("snapshot-files")
    snapshot.add_argument("--source", required=True)
    snapshot.add_argument("--destination", required=True)
    snapshot.add_argument("--inventory", required=True)
    snapshot.set_defaults(handler=snapshot_files_command)

    verify = commands.add_parser("verify-files")
    verify.add_argument("--source", required=True)
    verify.add_argument("--inventory", required=True)
    verify.set_defaults(handler=verify_files_command)

    create = commands.add_parser("create")
    create.add_argument("--backup-root", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--private-root", required=True)
    create.add_argument("--repository-root", required=True)
    create.add_argument("--application-revision")
    create.add_argument("--database-name", required=True)
    create.add_argument("--application-role", required=True)
    create.add_argument("--host", required=True)
    create.add_argument("--port", type=int, required=True)
    create.add_argument("--pg-dump", required=True)
    create.add_argument("--psql", required=True)
    create.set_defaults(handler=create_backup)

    restore = commands.add_parser("restore")
    restore.add_argument("--backup-root", required=True)
    restore.add_argument("--backup-name", required=True)
    restore.add_argument("--restore-root", required=True)
    restore.add_argument("--database-name", required=True)
    restore.add_argument("--storage-name", required=True)
    restore.add_argument("--pg-restore", required=True)
    restore.add_argument("--psql", required=True)
    restore.add_argument("--createdb", required=True)
    restore.add_argument("--host", required=True)
    restore.add_argument("--port", type=int, required=True)
    restore.add_argument("--owner", required=True)
    restore.add_argument("--application-role", required=True)
    restore.set_defaults(handler=restore_backup)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.handler(args)
    except BackupError as error:
        print(f"backup: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
