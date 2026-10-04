"""Validate a downloaded Google web OAuth client and install a local shell file.

This utility is intentionally local-only. It does not contact Google, enable the
application integration, exchange OAuth codes, or store access tokens.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import secrets
import shlex
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_REDIRECT_URI = "http://127.0.0.1:8765/oauth/callback"
MAX_CREDENTIAL_FILE_BYTES = 64 * 1024
ALLOWED_AUTH_URIS = {
    "https://accounts.google.com/o/oauth2/auth",
    "https://accounts.google.com/o/oauth2/v2/auth",
}
ALLOWED_TOKEN_URI = "https://oauth2.googleapis.com/token"
REDIRECT_URI_ERROR = (
    "The redirect URI must be HTTPS or a literal HTTP loopback/localhost URI without extras."
)
DESTINATION_EXISTS_ERROR = (
    "An existing local credential environment file was not replaced. Use --replace after review."
)
PUBLICATION_UNCERTAIN_ERROR = (
    "Credential environment was published, but final cleanup or durability could not be confirmed. "
    "Inspect the local file before retrying."
)
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class SetupError(Exception):
    """A controlled, non-sensitive credential setup error."""


class CredentialFileError(SetupError):
    """The source file could not be safely read as credential JSON."""


class CredentialValidationError(SetupError):
    """The credential document is not an allowed Google web OAuth client."""


class OutputSafetyError(SetupError):
    """The local destination cannot be safely updated."""


class PublicationUncertainError(SetupError):
    """The destination was published, but its final local state is uncertain."""


@dataclass(frozen=True)
class GoogleWebOAuthCredential:
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    redirect_uri: str


class SafeArgumentParser(argparse.ArgumentParser):
    """Avoid echoing supplied paths or values when command parsing fails."""

    def error(self, message: str) -> None:
        del message
        self.exit(2, "Error: invalid command. Run with --help for usage.\n")


def _read_credential_document(source: Path) -> dict[str, object]:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(source, flags)
    except OSError as exc:
        raise CredentialFileError(
            "Credential JSON must be a regular file of at most 64 KiB."
        ) from exc

    try:
        source_stat = os.fstat(descriptor)
        if not stat.S_ISREG(source_stat.st_mode):
            raise CredentialFileError("Credential JSON must be a regular file of at most 64 KiB.")
        if source_stat.st_size > MAX_CREDENTIAL_FILE_BYTES:
            raise CredentialFileError("Credential JSON must be a regular file of at most 64 KiB.")
        with os.fdopen(descriptor, "rb", closefd=True) as credential_file:
            descriptor = -1
            raw_document = credential_file.read(MAX_CREDENTIAL_FILE_BYTES + 1)
    finally:
        if descriptor != -1:
            os.close(descriptor)

    if len(raw_document) > MAX_CREDENTIAL_FILE_BYTES:
        raise CredentialFileError("Credential JSON must be a regular file of at most 64 KiB.")
    try:
        document = json.loads(raw_document.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CredentialFileError("Credential JSON could not be read.") from exc
    if not isinstance(document, dict):
        raise CredentialValidationError(
            "Credential JSON must contain a Google OAuth Web application client."
        )
    return document


def _require_string(value: object, message: str) -> str:
    if not isinstance(value, str) or not value:
        raise CredentialValidationError(message)
    return value


def _validate_redirect_uri(redirect_uri: str) -> None:
    if not redirect_uri or any(character.isspace() for character in redirect_uri):
        raise CredentialValidationError(REDIRECT_URI_ERROR)
    if "?" in redirect_uri or "#" in redirect_uri:
        raise CredentialValidationError(REDIRECT_URI_ERROR)
    try:
        parsed = urlsplit(redirect_uri)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise CredentialValidationError(REDIRECT_URI_ERROR) from exc

    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise CredentialValidationError(REDIRECT_URI_ERROR)
    if port is not None and not 0 < port < 65_536:
        raise CredentialValidationError(REDIRECT_URI_ERROR)
    if parsed.scheme == "https":
        return

    if hostname.lower() == "localhost":
        return
    try:
        is_loopback = ipaddress.ip_address(hostname).is_loopback
    except ValueError as exc:
        raise CredentialValidationError(REDIRECT_URI_ERROR) from exc
    if not is_loopback:
        raise CredentialValidationError(REDIRECT_URI_ERROR)


def _validate_credential(source: Path, redirect_uri: str) -> GoogleWebOAuthCredential:
    document = _read_credential_document(source)
    if set(document) != {"web"} or not isinstance(document["web"], dict):
        raise CredentialValidationError(
            "Credential JSON must contain only a Google OAuth Web application client."
        )
    web = document["web"]

    client_id = _require_string(
        web.get("client_id"), "Credential JSON must contain a Google OAuth Web application client."
    )
    if not client_id.endswith(".apps.googleusercontent.com"):
        raise CredentialValidationError(
            "Credential JSON must contain a Google OAuth Web application client."
        )
    client_secret = _require_string(
        web.get("client_secret"), "Credential JSON must contain a non-empty client secret."
    )

    redirect_uris = web.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not all(
        isinstance(candidate, str) for candidate in redirect_uris
    ):
        raise CredentialValidationError(
            "Credential JSON must contain redirect_uris for this Web client."
        )
    _validate_redirect_uri(redirect_uri)
    if redirect_uri not in redirect_uris:
        raise CredentialValidationError(
            "The selected redirect URI must exactly match an entry in redirect_uris."
        )

    auth_uri = web.get("auth_uri")
    if auth_uri is not None and (
        not isinstance(auth_uri, str) or auth_uri not in ALLOWED_AUTH_URIS
    ):
        raise CredentialValidationError(
            "Credential JSON has an unsupported authorization endpoint."
        )
    token_uri = web.get("token_uri")
    if token_uri is not None and (not isinstance(token_uri, str) or token_uri != ALLOWED_TOKEN_URI):
        raise CredentialValidationError("Credential JSON has an unsupported token endpoint.")

    return GoogleWebOAuthCredential(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
    )


def _directory_flags() -> int:
    return (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )


def _open_directory(path: Path) -> int:
    try:
        return os.open(path, _directory_flags())
    except OSError as exc:
        raise OutputSafetyError("The local credential environment file was not changed.") from exc


def _open_or_create_private_directory(parent_descriptor: int, name: str) -> int:
    try:
        entry_stat = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
    except FileNotFoundError:
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent_descriptor)
        except FileExistsError:
            pass
        except OSError as exc:
            raise OutputSafetyError(
                "The local credential environment file was not changed."
            ) from exc
        try:
            entry_stat = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
        except OSError as exc:
            raise OutputSafetyError(
                "The local credential environment file was not changed."
            ) from exc
    except OSError as exc:
        raise OutputSafetyError("The local credential environment file was not changed.") from exc

    if not stat.S_ISDIR(entry_stat.st_mode):
        raise OutputSafetyError("The local credential environment file was not changed.")
    try:
        descriptor = os.open(name, _directory_flags(), dir_fd=parent_descriptor)
    except OSError as exc:
        raise OutputSafetyError("The local credential environment file was not changed.") from exc
    try:
        if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise OutputSafetyError("The local credential environment file was not changed.")
        os.fchmod(descriptor, 0o700)
    except OSError as exc:
        os.close(descriptor)
        raise OutputSafetyError("The local credential environment file was not changed.") from exc
    except SetupError:
        os.close(descriptor)
        raise
    return descriptor


def _open_private_output_directory() -> int:
    root_descriptor = _open_directory(PROJECT_ROOT)
    local_descriptor = -1
    try:
        local_descriptor = _open_or_create_private_directory(root_descriptor, ".local")
        return _open_or_create_private_directory(local_descriptor, "google-health")
    finally:
        if local_descriptor != -1:
            os.close(local_descriptor)
        os.close(root_descriptor)


def _validate_destination(directory_descriptor: int, *, replace: bool) -> None:
    try:
        destination_stat = os.stat(
            "environment.sh", dir_fd=directory_descriptor, follow_symlinks=False
        )
    except FileNotFoundError:
        return
    except OSError as exc:
        raise OutputSafetyError("The local credential environment file was not changed.") from exc

    if not stat.S_ISREG(destination_stat.st_mode) or destination_stat.st_nlink != 1:
        raise OutputSafetyError("The local credential environment file was not changed.")
    if not replace:
        raise OutputSafetyError(DESTINATION_EXISTS_ERROR)


def _create_temporary_file(directory_descriptor: int) -> tuple[int, str]:
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    for _ in range(10):
        temporary_name = f".environment.sh.{secrets.token_hex(16)}.tmp"
        try:
            return (
                os.open(temporary_name, flags, 0o600, dir_fd=directory_descriptor),
                temporary_name,
            )
        except FileExistsError:
            continue
        except OSError as exc:
            raise OutputSafetyError(
                "The local credential environment file was not changed."
            ) from exc
    raise OutputSafetyError("The local credential environment file was not changed.")


def _publish_without_replacing(directory_descriptor: int, temporary_name: str) -> None:
    """Publish a same-directory temporary file only if the destination is still absent."""

    try:
        os.link(
            temporary_name,
            "environment.sh",
            src_dir_fd=directory_descriptor,
            dst_dir_fd=directory_descriptor,
            follow_symlinks=False,
        )
    except FileExistsError as exc:
        raise OutputSafetyError(DESTINATION_EXISTS_ERROR) from exc
    except OSError as exc:
        raise OutputSafetyError("The local credential environment file was not changed.") from exc

    try:
        os.unlink(temporary_name, dir_fd=directory_descriptor)
    except OSError as exc:
        raise PublicationUncertainError(PUBLICATION_UNCERTAIN_ERROR) from exc


def _environment_contents(credential: GoogleWebOAuthCredential) -> bytes:
    values = {
        "GOOGLE_OAUTH_CLIENT_ID": credential.client_id,
        "GOOGLE_OAUTH_CLIENT_SECRET": credential.client_secret,
        "GOOGLE_OAUTH_REDIRECT_URI": credential.redirect_uri,
    }
    return "".join(
        f"export {name}={shlex.quote(value)}\n" for name, value in values.items()
    ).encode("utf-8")


def _write_all(descriptor: int, content: bytes) -> None:
    pending = memoryview(content)
    while pending:
        written = os.write(descriptor, pending)
        if written <= 0:
            raise OutputSafetyError("The local credential environment file was not changed.")
        pending = pending[written:]


def _install_environment(credential: GoogleWebOAuthCredential, *, replace: bool) -> Path:
    directory_descriptor = _open_private_output_directory()
    temporary_descriptor = -1
    temporary_name: str | None = None
    published = False
    destination = PROJECT_ROOT / ".local" / "google-health" / "environment.sh"
    try:
        _validate_destination(directory_descriptor, replace=replace)
        temporary_descriptor, temporary_name = _create_temporary_file(directory_descriptor)
        try:
            os.fchmod(temporary_descriptor, 0o600)
            _write_all(temporary_descriptor, _environment_contents(credential))
            os.fsync(temporary_descriptor)
        finally:
            if temporary_descriptor != -1:
                os.close(temporary_descriptor)
                temporary_descriptor = -1

        if replace:
            # Recheck immediately before the atomic replacement. os.replace never
            # follows a final symlink, and the directory descriptor anchors it.
            _validate_destination(directory_descriptor, replace=True)
            os.replace(
                temporary_name,
                "environment.sh",
                src_dir_fd=directory_descriptor,
                dst_dir_fd=directory_descriptor,
            )
            published = True
        else:
            _publish_without_replacing(directory_descriptor, temporary_name)
            published = True
        temporary_name = None
        try:
            os.fsync(directory_descriptor)
        except OSError as exc:
            if published:
                raise PublicationUncertainError(PUBLICATION_UNCERTAIN_ERROR) from exc
            raise
    except OSError as exc:
        raise OutputSafetyError("The local credential environment file was not changed.") from exc
    finally:
        if temporary_descriptor != -1:
            os.close(temporary_descriptor)
        if temporary_name is not None:
            try:
                os.unlink(temporary_name, dir_fd=directory_descriptor)
            except OSError:
                pass
        os.close(directory_descriptor)
    return destination


def _print_success(credential: GoogleWebOAuthCredential, destination: Path | None) -> None:
    if destination is not None:
        print(f"Saved local environment file: {shlex.quote(str(destination))}")
    else:
        print("Credential JSON is locally valid.")
    print(f"Selected redirect URI: {credential.redirect_uri}")
    print(
        "Next step: use the separate loopback OAuth preflight before application data publication."
    )
    print("local format validated; Google API access not tested")


def _print_error(error: SetupError) -> None:
    print(f"Error: {error}", file=sys.stderr)
    print(
        "Use a downloaded Google OAuth Web application client JSON file; service accounts, "
        "API keys, and installed-app clients are not accepted.",
        file=sys.stderr,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = SafeArgumentParser(
        description="Validate a Google web OAuth client JSON without contacting Google."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command_name in ("install", "check"):
        command = subparsers.add_parser(
            command_name, help=f"{command_name} a downloaded Web client JSON"
        )
        command.add_argument("json_path", type=Path, metavar="JSON_PATH")
        command.add_argument("--redirect-uri", default=DEFAULT_REDIRECT_URI, metavar="URI")
    install = subparsers.choices["install"]
    install.add_argument(
        "--replace", action="store_true", help="replace an existing safe local file"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    arguments = parser.parse_args(argv)
    try:
        credential = _validate_credential(arguments.json_path, arguments.redirect_uri)
        if arguments.command == "check":
            _print_success(credential, None)
        else:
            destination = _install_environment(credential, replace=arguments.replace)
            _print_success(credential, destination)
    except SetupError as error:
        _print_error(error)
        return 2
    # This final boundary prevents an unexpected implementation error from printing
    # an exception representation that might contain credential-derived data.
    except Exception:  # noqa: BLE001
        print("Error: credential setup did not complete.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
