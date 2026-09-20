"""Static regression checks for the intentionally unexecuted lab container package."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_lab_package_has_locked_nonroot_same_origin_production_topology() -> None:
    required = {
        "deploy/compose.yaml",
        "deploy/Dockerfile.api",
        "deploy/Dockerfile.web",
        "deploy/Caddyfile",
        "deploy/initdb/01-create-roles.sh",
        "deploy/container-entrypoint.sh",
        "deploy/container-migrate.sh",
        "deploy/container-bootstrap-admin.sh",
        "deploy/container-backup.sh",
        "deploy/container-restore.sh",
        ".dockerignore",
    }
    assert all((ROOT / path).is_file() for path in required)

    compose = _read("deploy/compose.yaml")
    parsed = yaml.safe_load(compose)
    services = parsed["services"]
    expected_services = {
        "db",
        "api",
        "worker",
        "web",
        "migrate",
        "bootstrap-admin",
        "backup",
        "restore",
        "volume-init",
    }
    assert expected_services <= set(services)
    assert services["db"]["image"] == "postgres:16.15-bookworm"
    assert "ports" not in services["db"]
    assert services["api"]["build"] == {"context": "..", "dockerfile": "deploy/Dockerfile.api"}
    assert services["worker"]["build"] == services["api"]["build"]
    assert services["web"]["build"] == {"context": "..", "dockerfile": "deploy/Dockerfile.web"}
    assert services["api"]["user"] == services["worker"]["user"] == "10001:10001"
    assert services["backup"]["volumes"][0].endswith(":ro")
    assert "fieldwork-postgres" in parsed["volumes"]
    assert "chmod 700 /volumes" in services["volume-init"]["command"][-1]
    assert "image: postgres:16.15-bookworm" in compose
    db_section = compose.split("  db:\n", 1)[1].split("  api:\n", 1)[0]
    assert "ports:" not in db_section
    assert 'user: "10001:10001"' in compose
    assert "fieldwork_app_pgpass" in compose
    assert "fieldwork_restore_pgpass" in compose
    assert 'profiles: ["maintenance"]' in compose
    assert "demo-bootstrap" not in compose
    assert "APP_ENV: production" in compose
    assert 'DEMO_MODE: "false"' in compose
    assert 'COOKIE_SECURE: "true"' in compose
    assert "https://${FIELDWORK_HOSTNAME" in compose

    api_dockerfile = _read("deploy/Dockerfile.api")
    assert "backend/uv.lock" in api_dockerfile
    assert "uv sync --frozen" in api_dockerfile
    assert "UV_PROJECT_ENVIRONMENT=/opt/fieldwork/.venv" in api_dockerfile
    assert "--no-editable" in api_dockerfile
    assert (
        "COPY --from=build --chown=fieldwork:fieldwork /opt/fieldwork/.venv /opt/fieldwork/.venv"
        in api_dockerfile
    )
    assert "USER fieldwork" in api_dockerfile
    assert "FROM postgres:16.15-bookworm AS build" in api_dockerfile

    web_dockerfile = _read("deploy/Dockerfile.web")
    assert "pnpm install --frozen-lockfile" in web_dockerfile
    assert "frontend/pnpm-workspace.yaml" in web_dockerfile
    assert "ENV IBM_TELEMETRY_DISABLED=true" in web_dockerfile
    assert web_dockerfile.index("ENV IBM_TELEMETRY_DISABLED=true") < web_dockerfile.index(
        "pnpm install --frozen-lockfile"
    )
    assert "FROM caddy:2.11.4-alpine" in web_dockerfile
    assert "USER fieldwork" in web_dockerfile

    workspace_policy = yaml.safe_load(_read("frontend/pnpm-workspace.yaml"))
    assert workspace_policy["allowBuilds"]["esbuild"] is True
    assert workspace_policy["allowBuilds"]["@parcel/watcher"] is False
    for package in (
        "@carbon/colors",
        "@carbon/feature-flags",
        "@carbon/grid",
        "@carbon/icon-helpers",
        "@carbon/icons-react",
        "@carbon/layout",
        "@carbon/motion",
        "@carbon/react",
        "@carbon/styles",
        "@carbon/themes",
        "@carbon/type",
        "@carbon/utilities",
        "@ibm/plex",
        "@ibm/plex-mono",
        "@ibm/plex-sans",
        "@ibm/plex-sans-arabic",
        "@ibm/plex-sans-devanagari",
        "@ibm/plex-sans-hebrew",
        "@ibm/plex-sans-thai",
        "@ibm/plex-sans-thai-looped",
        "@ibm/plex-serif",
    ):
        assert workspace_policy["allowBuilds"][package] is False

    caddyfile = _read("deploy/Caddyfile")
    assert "handle /api/*" in caddyfile
    assert "reverse_proxy api:8000" in caddyfile
    assert "handle {" in caddyfile
    assert "output discard" in caddyfile
    assert 'Referrer-Policy "no-referrer"' in caddyfile
    assert "script-src 'self'" in caddyfile
    assert "style-src 'self' 'unsafe-inline'" in caddyfile

    admin_bootstrap = _read("deploy/container-bootstrap-admin.sh")
    assert "--password-stdin" in admin_bootstrap
    assert "--password " not in admin_bootstrap
    assert "FIELDWORK_ADMIN_PASSWORD_FILE" in admin_bootstrap
    assert '-s "$FIELDWORK_ADMIN_PASSWORD_FILE"' in admin_bootstrap
    assert "grep -Eq '^[0-9a-f]{40}$'" in _read("deploy/container-backup.sh")

    assert "FIELDWORK_ADMIN_EMAIL: ${FIELDWORK_ADMIN_EMAIL:-}" in compose
    assert (
        "FIELDWORK_APPLICATION_REVISION: ${FIELDWORK_APPLICATION_REVISION:-invalid-unset}"
        in compose
    )
    assert "./placeholders/maintenance-admin-password" in compose
    assert (ROOT / "deploy/placeholders/maintenance-admin-password").read_bytes() == b""

    dockerignore = _read(".dockerignore")
    for excluded in (".local/", ".worktrees/", "backend/.venv/", "frontend/node_modules/"):
        assert excluded in dockerignore

    operations = _read("docs/OPERATIONS.md")
    assert "Compose `file:` secrets are bind mounts" in operations
    assert "chown 999:999" in operations
    assert "chown 10001:10001" in operations
    assert "chmod 0400" in operations
    assert "world-readable" in operations
    assert "/opt/fieldwork/deploy/container-backup.sh backup-identifier" in operations
    assert "/opt/fieldwork/deploy/container-restore.sh backup-identifier" in operations
    assert operations.index("run --rm volume-init") < operations.index("up -d db")
    assert operations.index("up -d db") < operations.index("run --rm migrate")
    assert operations.index("run --rm migrate") < operations.index("run --rm bootstrap-admin")
    assert operations.index("run --rm bootstrap-admin") < operations.index("up -d api worker web")
