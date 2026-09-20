#!/usr/bin/env python3
"""Verify a local synthetic restore through authorized Fieldwork API routes.

This is deliberately a native rehearsal aid, not a general restore mechanism.
It opens two in-process FastAPI applications against a source and an already
restored local database, logs in as the local demonstration researcher, compares
a representative authorized query and export artifact, and writes safe evidence.
Credentials are supplied only through libpq's protected environment handling.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

DATABASE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
EXPECTED_REVISION = "20260919_0008"
ORIGIN = "http://testserver"


class RehearsalError(RuntimeError):
    """A safe failure message for local recovery evidence."""


def _database_name(value: str, *, restored: bool) -> str:
    if not DATABASE_PATTERN.fullmatch(value):
        raise RehearsalError("database name contains unsupported characters")
    if restored and not value.startswith("fitbit_restore_"):
        raise RehearsalError("restored database name must begin with fitbit_restore_")
    return value


def _private_directory(raw_path: str, *, label: str) -> Path:
    path = Path(os.path.abspath(os.path.expanduser(raw_path)))
    current = Path(path.anchor)
    for component in path.parts[1:]:
        current /= component
        try:
            path_status = current.lstat()
        except FileNotFoundError as error:
            raise RehearsalError(f"{label} is missing") from error
        except OSError as error:
            raise RehearsalError(f"{label} cannot be inspected") from error
        if stat.S_ISLNK(path_status.st_mode):
            raise RehearsalError(f"{label} must not contain a symbolic link")
    try:
        path_status = path.lstat()
    except OSError as error:
        raise RehearsalError(f"{label} cannot be inspected") from error
    if not stat.S_ISDIR(path_status.st_mode) or stat.S_IMODE(path_status.st_mode) & 0o077:
        raise RehearsalError(f"{label} is not a private directory")
    return path


def _output_path(raw_path: str) -> Path:
    path = Path(os.path.abspath(os.path.expanduser(raw_path)))
    if path.name == "":
        raise RehearsalError("evidence output path is invalid")
    parent = path.parent
    current = Path(parent.anchor)
    for component in parent.parts[1:]:
        current /= component
        try:
            path_status = current.lstat()
        except FileNotFoundError:
            break
        except OSError as error:
            raise RehearsalError("evidence output directory cannot be inspected") from error
        if stat.S_ISLNK(path_status.st_mode):
            raise RehearsalError("evidence output directory must not contain a symbolic link")
    if path.exists() or path.is_symlink():
        raise RehearsalError("evidence output already exists")
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    parent.chmod(0o700)
    return path


def _application_settings(*, database: str, storage: Path, args: argparse.Namespace):
    from app.config import Settings

    return Settings(
        app_env="development",
        database_url=(
            f"postgresql+psycopg://{args.application_role}@{args.host}:{args.port}/{database}"
        ),
        allowed_origins=[ORIGIN],
        public_web_origin=ORIGIN,
        cookie_secure=False,
        demo_mode=True,
        private_storage_root=storage,
    )


def _response_json(response, *, label: str) -> Any:
    if response.status_code != 200:
        raise RehearsalError(f"{label} was not authorized")
    return response.json()


def _capture(*, database: str, storage: Path, export_id: str, args: argparse.Namespace) -> dict[str, Any]:
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(_application_settings(database=database, storage=storage, args=args))) as client:
        ready = client.get("/api/ready")
        if ready.status_code != 200 or ready.json().get("schema_revision") != EXPECTED_REVISION:
            raise RehearsalError("restored application is not ready")
        login = client.post(
            "/api/auth/login",
            headers={"Origin": ORIGIN},
            json={"email": "researcher@example.test", "password": "fieldwork-demo-only"},
        )
        if login.status_code != 200:
            raise RehearsalError("local demonstration researcher could not log in")
        csrf_token = login.json().get("csrf_token")
        if not isinstance(csrf_token, str) or not csrf_token:
            raise RehearsalError("local demonstration login did not return CSRF state")
        studies = _response_json(client.get("/api/research/studies"), label="study list")
        study = next((item for item in studies if item.get("code") == "DEMO"), None)
        if not isinstance(study, dict) or not isinstance(study.get("id"), str):
            raise RehearsalError("primary demonstration study is unavailable")
        participants = _response_json(
            client.get(f"/api/research/studies/{study['id']}/participants"),
            label="participant list",
        )
        participant = next(
            (item for item in participants if item.get("participant_code") == "P-DEMO-001"),
            None,
        )
        if not isinstance(participant, dict) or not isinstance(participant.get("id"), str):
            raise RehearsalError("primary demonstration participant is unavailable")
        scope = f"/api/research/studies/{study['id']}/participants/{participant['id']}"
        daily = _response_json(
            client.get(
                scope + "/daily",
                params={
                    "start_date": "2026-03-09",
                    "end_date": "2026-03-09",
                    "metrics": "steps",
                },
            ),
            label="representative restored daily query",
        )
        sleep = _response_json(
            client.get(
                scope + "/sleep",
                params={"start_date": "2026-03-08", "end_date": "2026-03-08"},
            ),
            label="representative restored sleep query",
        )
        receipt = _response_json(
            client.get(f"/api/research/exports/{export_id}"), label="restored export receipt"
        )
        download = client.get(f"/api/research/exports/{export_id}/download")
        if download.status_code != 200:
            raise RehearsalError("restored export artifact is not authorized")
        try:
            with zipfile.ZipFile(BytesIO(download.content)) as archive:
                manifest = json.loads(archive.read("manifest.json"))
        except (KeyError, OSError, ValueError, zipfile.BadZipFile) as error:
            raise RehearsalError("restored export artifact manifest is invalid") from error
        logout = client.post(
            "/api/auth/logout",
            headers={"Origin": ORIGIN, "X-CSRF-Token": csrf_token},
        )
        if logout.status_code != 204 or client.get("/api/auth/me").status_code != 401:
            raise RehearsalError("rehearsal session did not close safely")

    if not isinstance(daily, dict) or not isinstance(sleep, dict) or not isinstance(receipt, dict):
        raise RehearsalError("restored query response is invalid")
    daily_rows = daily.get("rows")
    sleep_rows = sleep.get("rows")
    if not isinstance(daily_rows, list) or not isinstance(sleep_rows, list):
        raise RehearsalError("restored query response is invalid")
    if len(daily_rows) != 1 or daily_rows[0].get("local_date") != "2026-03-09":
        raise RehearsalError("representative restored daily row is missing")
    if len(sleep_rows) != 1 or str(sleep_rows[0].get("asleep_minutes")) != "360.0000":
        raise RehearsalError("representative restored sleep row is invalid")
    if not isinstance(manifest, dict):
        raise RehearsalError("restored export artifact manifest is invalid")
    return {
        "study_code": study["code"],
        "participant_code": participant["participant_code"],
        "daily_rows": daily_rows,
        "sleep_asleep_minutes": str(sleep_rows[0]["asleep_minutes"]),
        "export_status": receipt.get("status"),
        "export_result_counts": receipt.get("result_counts"),
        "export_sha256": hashlib.sha256(download.content).hexdigest(),
        "export_size_bytes": len(download.content),
        "manifest": manifest,
    }


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fieldwork local recovery rehearsal verifier")
    parser.add_argument("--source-database", required=True)
    parser.add_argument("--restored-database", required=True)
    parser.add_argument("--source-private-root", required=True)
    parser.add_argument("--restored-private-root", required=True)
    parser.add_argument("--export-id", required=True)
    parser.add_argument("--application-role", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--output", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.host not in {"127.0.0.1", "localhost"}:
            raise RehearsalError("recovery rehearsal host must be loopback")
        if not 1024 <= args.port <= 65535:
            raise RehearsalError("recovery rehearsal port is invalid")
        _database_name(args.application_role, restored=False)
        source_database = _database_name(args.source_database, restored=False)
        restored_database = _database_name(args.restored_database, restored=True)
        source_storage = _private_directory(args.source_private_root, label="source private root")
        restored_storage = _private_directory(
            args.restored_private_root, label="restored private root"
        )
        output = _output_path(args.output)
        source = _capture(
            database=source_database,
            storage=source_storage,
            export_id=args.export_id,
            args=args,
        )
        restored = _capture(
            database=restored_database,
            storage=restored_storage,
            export_id=args.export_id,
            args=args,
        )
        if source != restored:
            raise RehearsalError("restored query or export manifest does not match source")
        _atomic_json(
            output,
            {
                "status": "passed",
                "schema_revision": EXPECTED_REVISION,
                "source_database": source_database,
                "restored_database": restored_database,
                "export_sha256": source["export_sha256"],
                "export_size_bytes": source["export_size_bytes"],
                "authorized_query_and_manifest_match": True,
            },
        )
        print("recovery rehearsal: authorized query and export manifest match")
        return 0
    except RehearsalError as error:
        print(f"recovery rehearsal: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(project_root / "backend"))
    raise SystemExit(main())
