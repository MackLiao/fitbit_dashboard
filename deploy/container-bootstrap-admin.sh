#!/bin/sh
# Reads exactly one administrator password from a protected file via stdin.
# It is never placed in a command-line argument.
set -eu

: "${FIELDWORK_ADMIN_EMAIL:?FIELDWORK_ADMIN_EMAIL is required}"
: "${FIELDWORK_ADMIN_PASSWORD_FILE:=/run/secrets/fieldwork_admin_password}"
if [ ! -s "$FIELDWORK_ADMIN_PASSWORD_FILE" ]; then
    echo "fieldwork: protected administrator password file is unavailable or empty" >&2
    exit 2
fi

exec fieldwork bootstrap-admin --email "$FIELDWORK_ADMIN_EMAIL" --password-stdin < "$FIELDWORK_ADMIN_PASSWORD_FILE"
