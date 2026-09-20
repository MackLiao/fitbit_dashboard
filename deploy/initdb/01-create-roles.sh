#!/bin/sh
# PostgreSQL executes this once while initializing a new empty volume. It uses
# protected secret files and psql's environment reader so passwords never enter
# argv, SQL history, or an echoed shell command.
set -eu
umask 077

: "${FIELDWORK_APP_PASSWORD_FILE:=/run/secrets/fieldwork_app_password}"
: "${FIELDWORK_RESTORE_PASSWORD_FILE:=/run/secrets/fieldwork_restore_password}"
for secret_file in "$FIELDWORK_APP_PASSWORD_FILE" "$FIELDWORK_RESTORE_PASSWORD_FILE"; do
    if [ ! -r "$secret_file" ]; then
        echo "fieldwork init: protected role password file is unavailable" >&2
        exit 2
    fi
done

export FIELDWORK_APP_PASSWORD="$(cat "$FIELDWORK_APP_PASSWORD_FILE")"
export FIELDWORK_RESTORE_PASSWORD="$(cat "$FIELDWORK_RESTORE_PASSWORD_FILE")"

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set ON_ERROR_STOP=1 <<'SQL'
\getenv fieldwork_app_password FIELDWORK_APP_PASSWORD
\getenv fieldwork_restore_password FIELDWORK_RESTORE_PASSWORD

SELECT format(
    'CREATE ROLE fieldwork_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD %L',
    :'fieldwork_app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fieldwork_app')
\gexec
SELECT format(
    'ALTER ROLE fieldwork_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD %L',
    :'fieldwork_app_password'
)
\gexec

SELECT format(
    'CREATE ROLE fieldwork_restore LOGIN NOSUPERUSER CREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD %L',
    :'fieldwork_restore_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fieldwork_restore')
\gexec
SELECT format(
    'ALTER ROLE fieldwork_restore LOGIN NOSUPERUSER CREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD %L',
    :'fieldwork_restore_password'
)
\gexec
GRANT fieldwork_app TO fieldwork_restore;

SELECT 'CREATE DATABASE fieldwork OWNER fieldwork_app'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'fieldwork')
\gexec
SQL

unset FIELDWORK_APP_PASSWORD FIELDWORK_RESTORE_PASSWORD
