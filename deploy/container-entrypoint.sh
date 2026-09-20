#!/bin/sh
# Stage a libpq password file in a private, non-volume runtime directory.
# Docker secret mounts may be world-readable to the container user, whereas
# libpq requires a private pgpass file. No password reaches argv or diagnostics.
set -eu
umask 077

if [ -n "${FIELDWORK_PGPASS_SECRET_FILE:-}" ]; then
    if [ ! -r "$FIELDWORK_PGPASS_SECRET_FILE" ]; then
        echo "fieldwork: protected PostgreSQL credential file is unavailable" >&2
        exit 2
    fi
    runtime_dir="${FIELDWORK_RUNTIME_SECRET_DIR:-/tmp/fieldwork-runtime}"
    mkdir -p "$runtime_dir"
    chmod 700 "$runtime_dir"
    pgpass_path="$runtime_dir/pgpass"
    cp "$FIELDWORK_PGPASS_SECRET_FILE" "$pgpass_path"
    chmod 600 "$pgpass_path"
    export PGPASSFILE="$pgpass_path"
fi

exec "$@"
