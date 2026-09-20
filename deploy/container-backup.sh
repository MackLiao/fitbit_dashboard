#!/bin/sh
# The operator first stops the API and worker together.  The backup helper
# copies every private file and records its hashes before returning success.
set -eu

if [ "$#" -ne 1 ]; then
    echo "usage: container-backup.sh <backup-name>" >&2
    exit 2
fi
: "${FIELDWORK_APPLICATION_REVISION:?FIELDWORK_APPLICATION_REVISION must be a 40-character revision}"
if ! printf '%s\n' "$FIELDWORK_APPLICATION_REVISION" | grep -Eq '^[0-9a-f]{40}$'; then
    echo "fieldwork: FIELDWORK_APPLICATION_REVISION must be a 40-character revision" >&2
    exit 2
fi

exec python3 /opt/fieldwork/scripts/backup.py create \
    --backup-root /var/lib/fieldwork/backups \
    --name "$1" \
    --private-root /var/lib/fieldwork/private-data \
    --repository-root /opt/fieldwork/app \
    --application-revision "$FIELDWORK_APPLICATION_REVISION" \
    --database-name fieldwork \
    --application-role fieldwork_app \
    --host db \
    --port 5432 \
    --pg-dump pg_dump \
    --psql psql
