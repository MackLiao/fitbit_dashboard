from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
BACKUP_HELPER = REPOSITORY_ROOT / "scripts" / "backup.py"


def _backup_module():
    spec = importlib.util.spec_from_file_location("stage5_backup", BACKUP_HELPER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _backup(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(BACKUP_HELPER), *arguments],
        check=False,
        capture_output=True,
        text=True,
    )


def test_backup_inventory_rejects_symlinks_escaping_paths_and_changed_files(tmp_path) -> None:
    source = tmp_path / "private-data"
    source_file = source / "raw" / "archive.zip"
    source_file.parent.mkdir(parents=True)
    source.chmod(0o700)
    source_file.parent.chmod(0o700)
    source_file.write_bytes(b"synthetic-private-payload")
    source_file.chmod(0o600)
    snapshot = tmp_path / "snapshot" / "files"
    inventory = tmp_path / "snapshot" / "file_inventory.json"

    created = _backup(
        "snapshot-files",
        "--source",
        str(source),
        "--destination",
        str(snapshot),
        "--inventory",
        str(inventory),
    )
    assert created.returncode == 0, created.stderr
    payload = json.loads(inventory.read_text())
    assert payload["files"] == [
        {
            "mode": "0600",
            "path": "raw/archive.zip",
            "sha256": "4ead2d5250a9851c1ed908eb26c2b048621824b0c81744bb4d6afd33a9ea934e",
            "size_bytes": 25,
        }
    ]
    verified = _backup("verify-files", "--source", str(snapshot), "--inventory", str(inventory))
    assert verified.returncode == 0

    (snapshot / "raw" / "archive.zip").write_bytes(b"changed-after-inventory")
    changed = _backup("verify-files", "--source", str(snapshot), "--inventory", str(inventory))
    assert changed.returncode != 0

    escaping = tmp_path / "escaping.json"
    escaping.write_text(
        json.dumps(
            {
                "format": "fieldwork-private-files/v1",
                "files": [
                    {
                        "path": "../outside.bin",
                        "sha256": "0" * 64,
                        "size_bytes": 0,
                        "mode": "0600",
                    }
                ],
            }
        )
    )
    escaped = _backup("verify-files", "--source", str(snapshot), "--inventory", str(escaping))
    assert escaped.returncode != 0

    linked_source = tmp_path / "linked-source"
    linked_source.mkdir()
    os.symlink(source_file, linked_source / "raw-link")
    rejected = _backup(
        "snapshot-files",
        "--source",
        str(linked_source),
        "--destination",
        str(tmp_path / "linked-snapshot"),
        "--inventory",
        str(tmp_path / "linked-inventory.json"),
    )
    assert rejected.returncode != 0


def test_backup_inventory_rejects_a_symlinked_private_root_without_chmodding_target(
    tmp_path,
) -> None:
    external = tmp_path / "external"
    external.mkdir(mode=0o700)
    external.chmod(0o700)
    external_private = external / "private-data"
    external_private.mkdir(mode=0o700)
    external_private.chmod(0o700)
    external_payload = external_private / "payload.bin"
    external_payload.write_bytes(b"outside-private-data")
    external_payload.chmod(0o600)
    linked_root = tmp_path / "linked-private-root"
    linked_root.symlink_to(external, target_is_directory=True)

    rejected = _backup(
        "snapshot-files",
        "--source",
        str(linked_root / "private-data"),
        "--destination",
        str(tmp_path / "snapshot"),
        "--inventory",
        str(tmp_path / "inventory.json"),
    )

    assert rejected.returncode != 0
    assert external.stat().st_mode & 0o777 == 0o700
    assert not (tmp_path / "snapshot").exists()


def test_container_backup_can_supply_a_safe_immutable_application_revision(tmp_path) -> None:
    backup = _backup_module()
    assert backup._application_revision(tmp_path, "a" * 40) == "a" * 40
    assert backup.EXPECTED_ALEMBIC_REVISION == "20261004_0009"
    backup._validate_utc_timestamp("2026-09-19T22:00:00+00:00")
    with pytest.raises(backup.BackupError, match="application revision"):
        backup._application_revision(tmp_path, "not-a-commit")
    with pytest.raises(backup.BackupError, match="backup manifest"):
        backup._validate_utc_timestamp("2026-09-19T22:00:00")
