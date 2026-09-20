from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
REHEARSAL = REPOSITORY_ROOT / "scripts" / "recovery_rehearsal.py"


def test_recovery_rehearsal_refuses_a_non_loopback_target_before_accessing_data(tmp_path) -> None:
    output = tmp_path / "rehearsal.json"
    result = subprocess.run(
        [
            sys.executable,
            str(REHEARSAL),
            "--source-database",
            "fitbit_stage5_fieldwork",
            "--restored-database",
            "fitbit_restore_rehearsal",
            "--source-private-root",
            str(tmp_path / "source"),
            "--restored-private-root",
            str(tmp_path / "restored"),
            "--export-id",
            "00000000-0000-0000-0000-000000000000",
            "--application-role",
            "fieldwork_stage5_app",
            "--host",
            "192.0.2.20",
            "--port",
            "56441",
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "loopback" in result.stderr
    assert not output.exists()
