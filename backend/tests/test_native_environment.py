from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
NATIVE_COMMAND = REPOSITORY_ROOT / "scripts" / "fieldwork"

_CHILD_ENVIRONMENT_KEYS = (
    "TMPDIR",
    "TEMP",
    "TMP",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CONFIG_HOME",
    "PNPM_HOME",
    "PNPM_CONFIG_STORE_DIR",
    "PNPM_CONFIG_CACHE_DIR",
    "PNPM_CONFIG_STATE_DIR",
    "pnpm_config_store_dir",
    "pnpm_config_cache_dir",
    "pnpm_config_state_dir",
    "UV_CACHE_DIR",
    "UV_PROJECT_ENVIRONMENT",
    "IBM_TELEMETRY_DISABLED",
)


def _write_capture_harness(tmp_path: Path) -> tuple[Path, Path]:
    """Exercise the real launcher ordering with disposable child boundaries only."""

    relocated_root = tmp_path / "relocated checkout with spaces"
    (relocated_root / "scripts").mkdir(parents=True)
    (relocated_root / "backend").mkdir()
    vite = relocated_root / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
    vite.parent.mkdir(parents=True)
    vite.touch()
    runtime_root = relocated_root / ".local" / "native-environment"
    python = runtime_root / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)

    capture = tmp_path / "capture-child-environment.py"
    capture.write_text(
        "from pathlib import Path\n"
        "import json, os, sys, tempfile\n"
        f"keys = {list(_CHILD_ENVIRONMENT_KEYS)!r}\n"
        "entry = {\n"
        "    'argv': sys.argv[1:],\n"
        "    'environment': {key: os.environ.get(key) for key in keys},\n"
        "    'temp_candidates': tempfile._candidate_tempdir_list(),\n"
        "}\n"
        "capture_file = Path(os.environ['FIELDWORK_TEST_CAPTURE_FILE'])\n"
        "with capture_file.open('a', encoding='utf-8') as stream:\n"
        "    stream.write(json.dumps(entry) + '\\n')\n",
        encoding="utf-8",
    )
    for tool in ("capture-uv", "capture-pnpm"):
        executable = tmp_path / tool
        executable.write_text(
            '#!/bin/bash\nexec "$FIELDWORK_TEST_PYTHON" "$FIELDWORK_TEST_CAPTURE" "$0" "$@"\n',
            encoding="utf-8",
        )
        executable.chmod(0o700)

    source = NATIVE_COMMAND.read_text(encoding="utf-8")
    launcher, separator, tail = source.rpartition('\nmain "$@"')
    assert separator and not tail.strip()
    harness = relocated_root / "scripts" / "fieldwork"
    harness.write_text(
        launcher
        + r"""
LOCAL_ROOT_INPUT="$ROOT/.local/native-environment"
resolve_python() { PYTHON_BIN="$FIELDWORK_TEST_PYTHON"; }
resolve_node() { NODE_BIN="$FIELDWORK_TEST_PYTHON"; PNPM_BIN="$FIELDWORK_TEST_PNPM"; }
resolve_uv() { UV_BIN="$FIELDWORK_TEST_UV"; }
resolve_postgres() { :; }
check_workspace_space() { :; }
initialize_postgres_cluster() { :; }
start_postgres() { :; }
ensure_database() { :; }
ensure_test_database() { :; }
write_runtime_env() { :; }
load_runtime_env() { :; }
run_backend_tool() { "$FIELDWORK_TEST_PYTHON" "$FIELDWORK_TEST_CAPTURE" "backend-tool:$1"; }
ensure_service_port_available_or_owned() { :; }
wait_for_http() { :; }
assert_owned_service_after_readiness() { :; }
set_runtime_paths_original="$(declare -f set_runtime_paths)"
eval "${set_runtime_paths_original/set_runtime_paths/set_runtime_paths_original}"
set_runtime_paths() { set_runtime_paths_original; RUNTIME_HELPER="$FIELDWORK_TEST_CAPTURE"; }
case "$1" in
  bootstrap) bootstrap ;;
  start) start_services ;;
  test) run_tests ;;
  *) exit 64 ;;
esac
""",
        encoding="utf-8",
    )
    harness.chmod(0o700)
    return harness, runtime_root


def test_native_mutations_override_inherited_temp_and_dependency_state_before_children(
    tmp_path: Path,
) -> None:
    harness, runtime_root = _write_capture_harness(tmp_path)
    inherited_root = tmp_path / "inherited external state"
    environment = {
        **os.environ,
        "FIELDWORK_TEST_PYTHON": sys.executable,
        "FIELDWORK_TEST_CAPTURE": str(tmp_path / "capture-child-environment.py"),
        "FIELDWORK_TEST_UV": str(tmp_path / "capture-uv"),
        "FIELDWORK_TEST_PNPM": str(tmp_path / "capture-pnpm"),
        "TMPDIR": str(inherited_root / "tmpdir"),
        "TEMP": str(inherited_root / "temp"),
        "TMP": str(inherited_root / "tmp"),
        "XDG_CACHE_HOME": str(inherited_root / "cache"),
        "XDG_DATA_HOME": str(inherited_root / "data"),
        "XDG_STATE_HOME": str(inherited_root / "state"),
        "XDG_CONFIG_HOME": str(inherited_root / "config"),
        "PNPM_HOME": str(inherited_root / "pnpm-home"),
        "PNPM_CONFIG_STORE_DIR": str(inherited_root / "pnpm-store"),
        "PNPM_CONFIG_CACHE_DIR": str(inherited_root / "pnpm-cache"),
        "PNPM_CONFIG_STATE_DIR": str(inherited_root / "pnpm-state"),
        "pnpm_config_store_dir": str(inherited_root / "pnpm-store-lower"),
        "pnpm_config_cache_dir": str(inherited_root / "pnpm-cache-lower"),
        "pnpm_config_state_dir": str(inherited_root / "pnpm-state-lower"),
        "UV_CACHE_DIR": str(inherited_root / "uv-cache"),
        "UV_PROJECT_ENVIRONMENT": str(inherited_root / "uv-environment"),
    }
    captures: dict[str, list[dict[str, object]]] = {}
    expected_counts = {"bootstrap": 4, "start": 3, "test": 8}
    for command, expected_count in expected_counts.items():
        capture_file = tmp_path / f"{command}-children.jsonl"
        result = subprocess.run(
            ["/bin/bash", str(harness), command],
            cwd=tmp_path,
            env={**environment, "FIELDWORK_TEST_CAPTURE_FILE": str(capture_file)},
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        captures[command] = [json.loads(line) for line in capture_file.read_text().splitlines()]
        assert len(captures[command]) == expected_count

    expected_environment = {
        "TMPDIR": str(runtime_root / "tmp"),
        "TEMP": str(runtime_root / "tmp"),
        "TMP": str(runtime_root / "tmp"),
        "XDG_CACHE_HOME": str(runtime_root / "cache" / "xdg-cache"),
        "XDG_DATA_HOME": str(runtime_root / "runtime" / "xdg-data"),
        "XDG_STATE_HOME": str(runtime_root / "runtime" / "xdg-state"),
        "XDG_CONFIG_HOME": str(inherited_root / "config"),
        "PNPM_HOME": str(runtime_root / "runtime" / "pnpm-home"),
        "PNPM_CONFIG_STORE_DIR": str(runtime_root / "cache" / "pnpm-store"),
        "PNPM_CONFIG_CACHE_DIR": str(runtime_root / "cache" / "pnpm-cache"),
        "PNPM_CONFIG_STATE_DIR": str(runtime_root / "runtime" / "pnpm-state"),
        "pnpm_config_store_dir": str(runtime_root / "cache" / "pnpm-store"),
        "pnpm_config_cache_dir": str(runtime_root / "cache" / "pnpm-cache"),
        "pnpm_config_state_dir": str(runtime_root / "runtime" / "pnpm-state"),
        "UV_CACHE_DIR": str(runtime_root / "cache" / "uv"),
        "UV_PROJECT_ENVIRONMENT": str(runtime_root / "venv"),
        "IBM_TELEMETRY_DISABLED": "true",
    }
    for entries in captures.values():
        for entry in entries:
            assert entry["environment"] == expected_environment
            assert entry["temp_candidates"][0] == expected_environment["TMPDIR"]

    private_paths = {
        Path(value)
        for key, value in expected_environment.items()
        if key not in {"IBM_TELEMETRY_DISABLED", "XDG_CONFIG_HOME"}
    }
    for path in private_paths:
        assert path.is_dir()
        assert not path.is_symlink()
        assert stat.S_IMODE(path.stat().st_mode) == 0o700
    assert not inherited_root.exists()
