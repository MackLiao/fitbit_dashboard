#!/bin/sh
# A restore is restricted to an explicitly fresh fitbit_restore_* database and
# a fresh named storage root. The restore pgpass file contains the two required
# non-superuser credentials (restore role and application role).
set -eu

if [ "$#" -ne 3 ]; then
    echo "usage: container-restore.sh <backup-name> <fitbit_restore_database> <storage-name>" >&2
    exit 2
fi

exec python3 /opt/fieldwork/scripts/backup.py restore \
    --backup-root /var/lib/fieldwork/backups \
    --backup-name "$1" \
    --restore-root /var/lib/fieldwork/restores \
    --database-name "$2" \
    --storage-name "$3" \
    --pg-restore pg_restore \
    --psql psql \
    --createdb createdb \
    --host db \
    --port 5432 \
    --owner fieldwork_restore \
    --application-role fieldwork_app
