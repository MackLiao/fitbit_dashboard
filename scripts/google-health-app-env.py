"""Prepare a private application environment without changing the running demo.

Run with backend/.venv/bin/python. The callback must be registered separately in
Google Cloud. Existing application.env is never overwritten: it holds the key
needed to decrypt existing grants.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path

from cryptography.fernet import Fernet


def _installer():
    spec = importlib.util.spec_from_file_location(
        "fieldwork_google_installer",
        Path(__file__).with_name("google-health-credentials.py"),
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def prepare(source: Path, callback: str) -> Path:
    helper = _installer()
    helper._validate_redirect_uri(callback)
    from urllib.parse import urlsplit

    if urlsplit(callback).path != "/api/patient/sources/google/callback":
        raise ValueError("Use the application's Google callback path.")
    document = helper._read_credential_document(source)
    redirects = document.get("web", {}).get("redirect_uris", [])
    if not redirects:
        raise ValueError("A Google web OAuth client file is required.")
    credential = helper._validate_credential(source, redirects[0])
    values = {
        "GOOGLE_HEALTH_ENABLED": "true",
        "GOOGLE_OAUTH_CLIENT_ID": credential.client_id,
        "GOOGLE_OAUTH_CLIENT_SECRET": credential.client_secret,
        "GOOGLE_OAUTH_REDIRECT_URI": callback,
        "GOOGLE_TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    }

    def quote(value):
        # dotenv and Compose both accept single-quoted values without variable
        # interpolation. This file is configuration, never executable shell code.
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"

    content = "".join(
        f"{key}={quote(value)}\n" for key, value in values.items()
    ).encode()
    directory = helper._open_private_output_directory()
    descriptor, temporary = helper._create_temporary_file(directory)
    try:
        os.fchmod(descriptor, 0o600)
        helper._write_all(descriptor, content)
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = -1
        # Atomic no-replace publication: never replace or follow a symlink.
        os.link(
            temporary,
            "application.env",
            src_dir_fd=directory,
            dst_dir_fd=directory,
            follow_symlinks=False,
        )
        os.fsync(directory)
    finally:
        if descriptor != -1:
            os.close(descriptor)
        os.unlink(temporary, dir_fd=directory)
        os.close(directory)
    return helper.PROJECT_ROOT / ".local" / "google-health" / "application.env"


def main():
    parser = argparse.ArgumentParser(
        description="Prepare private Google application configuration."
    )
    parser.add_argument("json_path", type=Path)
    parser.add_argument(
        "--callback",
        default="http://127.0.0.1:5180/api/patient/sources/google/callback",
    )
    arguments = parser.parse_args()
    try:
        destination = prepare(arguments.json_path, arguments.callback)
    except FileExistsError:
        print(
            "Existing application.env was preserved; do not regenerate its encryption key.",
            file=sys.stderr,
        )
        return 2
    except Exception:  # noqa: BLE001 - do not print credential-bearing exceptions
        print(
            "Application configuration could not be prepared. "
            "Check the client file, callback and private directory.",
            file=sys.stderr,
        )
        return 1
    print(f"Saved protected configuration: {destination}")
    print(f"Register this exact callback in Google Cloud: {arguments.callback}")
    print("The running demonstration was not changed. No Google access was attempted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
