# Fieldwork operations

This document describes the native command surface and the separately supplied
lab container package. Native commands own only an ignored directory below the
checkout where the command resides. They never discover, reuse, repair, or stop
an unrelated PostgreSQL service, process, port, or private directory.

## Native prerequisites and paths

The native launcher needs Python 3.11 or newer, `uv`, PostgreSQL server/client
binaries, Node 24, and `pnpm`. It finds them on `PATH` when possible. An operator
can provide explicit executable locations without putting host-specific paths in
source-controlled configuration:

```sh
export FIELDWORK_PYTHON_BIN=/path/to/python3.11
export FIELDWORK_UV_BIN=/path/to/uv
export FIELDWORK_PG_BIN_DIR=/path/to/postgresql/bin
export FIELDWORK_NODE_BIN=/path/to/node-24
export FIELDWORK_PNPM_BIN=/path/to/pnpm
```

Use the command by absolute path when working outside the checkout; it resolves
its checkout from its own location, so spaces in a checkout path are safe:

```sh
/path/to/fieldwork/scripts/fieldwork help
```

By default it owns `.local/stage5-native` under that checkout. Runtime metadata,
logs, dependency caches, temporary files, the virtual environment, PostgreSQL
cluster and WAL, private files, backups, restores, and pytest files stay there.
`FIELDWORK_LOCAL_ROOT` may select another path **only** below that checkout's
`.local` directory. The launcher rejects symbolic links and `.` or `..` path
components before creating or changing permissions on its private directories.

Before a bulk bootstrap it checks free space on the workspace volume. The default
minimum is 4 GiB; set `FIELDWORK_MIN_FREE_KIB` only when an operator has assessed
the available workspace capacity. The defaults use loopback-only PostgreSQL,
API, and web ports `56441`, `8010`, and `5180`. They can be changed with
`FIELDWORK_NATIVE_PG_PORT`, `FIELDWORK_NATIVE_API_PORT`, and
`FIELDWORK_NATIVE_WEB_PORT` before the first bootstrap.

## Native commands

```sh
/path/to/fieldwork/scripts/fieldwork bootstrap
/path/to/fieldwork/scripts/fieldwork dev
/path/to/fieldwork/scripts/fieldwork start
/path/to/fieldwork/scripts/fieldwork status
/path/to/fieldwork/scripts/fieldwork stop
/path/to/fieldwork/scripts/fieldwork test
```

`bootstrap` is explicit: it checks space, synchronizes the locked backend and
frontend dependencies, initializes the dedicated cluster if absent, migrates it,
and idempotently seeds the synthetic demonstration. It preserves existing
imports, sharing decisions, and withdrawals rather than reseeding them. It is
not run on API import or ordinary service startup.

`dev` runs `bootstrap` followed by `start`. `start` starts only the already
bootstrapped PostgreSQL, API, worker, and Vite services. `status` validates the
recorded identity of each owned process and then asks `/api/ready`; it does not
infer ownership from a port. `stop` validates the recorded PID, operating-system
start time, exact command, working directory, and PostgreSQL data directory
before signalling any owned process. It never uses `pkill`, a port kill, or a
bare stale PID. Process logs are private under the native local root.

`/api/health` is liveness only. `/api/ready` checks database connectivity and
requires the complete Alembic version set to equal `20260919_0008`; success and
failure responses are cache-disabled and avoid credentials and private paths.
Use readiness for service launch checks.

`test` creates or uses only the launcher's `fitbit_test_*` database, runs the
PostgreSQL-backed backend suite, Ruff formatting/lint, frontend tests,
typechecking, and a production frontend build. It does not use SQLite.

Native mutations are serialized independently for each selected local root.
`bootstrap`, `dev`, `start`, `stop`, `test`, `backup`, and `restore` wait for
another mutation of that same runtime to finish before they initialize paths,
change runtime configuration, access its database, or start services. `status`
remains read-only: it does not create directories or change permissions. The
operation wrapper retains the lock through backup preflight, writer quiescing,
dump and private-file snapshot, and service restoration. On SIGINT or SIGTERM,
it finishes and reaps the protected command before releasing the lock, then
returns the interrupted status; operators should wait for that result before
starting another native operation.

## Administrator bootstrap

Migrations and account creation are explicit. For a non-demo environment, run
the CLI after migrations and provide a password through a prompt, a protected
stdin pipe, or a protected environment variable. Do not pass a password on a
command line:

```sh
cd /path/to/fieldwork/backend
fieldwork bootstrap-admin --email admin@lab.example
# or, with a protected input producer:
password-producer | fieldwork bootstrap-admin --email admin@lab.example --password-stdin
```

The CLI rejects empty passwords and values longer than the login API accepts.
It also rejects abbreviated options, so a password cannot be mistaken for a
similarly named flag.

## Backup and restore

A backup is an explicit operation, not a copy of live PostgreSQL data:

```sh
/path/to/fieldwork/scripts/fieldwork backup rehearsal-20260919
/path/to/fieldwork/scripts/fieldwork restore rehearsal-20260919 \
  fitbit_restore_rehearsal restored-storage
```

Backup names and restore storage names are restricted identifiers. The restore
database must be a fresh name beginning `fitbit_restore_`; an existing database
or storage root is refused. Before the dump, the native wrapper safely validates
and quiesces its API and worker as one group. It restarts only services that it
had verified as running when the backup completes or fails.

The backup contains a custom `pg_dump`, an application commit identifier, the
complete expected schema revision, UTC creation time, and an inventory of every
private file with path, SHA-256, size, and mode. This includes raw uploads,
retained `SourceObservationSnapshot` candidates, canonical partitions, generated
exports, and unreferenced retained files. No live PostgreSQL data directory is
copied.

Restore validates the database dump, inventory, and **all** file hashes before
creating a database or installing private files. It creates the database from
`template0`, restores with an explicit `--dbname`, rechecks the Alembic revision,
and verifies every database reference across raw contributions, dataset
partitions, source-observation snapshots, and export artifacts. The source
database and source storage are not modified.

Use a separate restored application configuration and perform an authorized
query/export-manifest comparison before treating a rehearsal as successful. Keep
the source rehearsal instance and its evidence until the comparison is recorded;
do not delete unrelated local state.

For the fixed local synthetic rehearsal, the repository includes a verifier that
opens in-process FastAPI applications against the source and restored databases.
It logs in as the demo researcher, compares an authorized March 9 query, March
8 sleep value, export receipt, and downloaded ZIP manifest, then writes only a
safe digest/result record. Run it with the native virtual environment after the
restore completes:

```sh
NATIVE_ROOT=/path/to/fieldwork/.local/stage5-native
"$NATIVE_ROOT/venv/bin/python" /path/to/fieldwork/scripts/recovery_rehearsal.py \
  --source-database fitbit_stage5_fieldwork \
  --restored-database fitbit_restore_rehearsal \
  --source-private-root "$NATIVE_ROOT/private-data" \
  --restored-private-root "$NATIVE_ROOT/restores/restored-storage/private-data" \
  --export-id REHEARSAL_EXPORT_ID \
  --application-role fieldwork_stage5_app \
  --port 56441 \
  --output "$NATIVE_ROOT/evidence/recovery-rehearsal.json"
```

The verifier accepts loopback hosts only and receives no password argument.

## Lab container package

`deploy/compose.yaml` is a lab package, not an executed deployment record. It
uses PostgreSQL 16.15, non-root API/worker containers, private named volumes, no
published database port, and Caddy on ports 80/443 with the frontend and `/api`
under one HTTPS origin. Caddy discards access logs so invitation-token URLs are
not written to an HTTP log.

Create protected secret files outside the repository. Normal runtime needs paths
for the PostgreSQL initializer, application role, restore role, and application
pgpass files, plus an HTTPS hostname:

```sh
export FIELDWORK_HOSTNAME=research.example.edu
export FIELDWORK_INIT_PASSWORD_FILE=/protected/fieldwork/init-password
export FIELDWORK_APP_PASSWORD_FILE=/protected/fieldwork/app-password
export FIELDWORK_RESTORE_PASSWORD_FILE=/protected/fieldwork/restore-password
export FIELDWORK_APP_PGPASS_FILE=/protected/fieldwork/app.pgpass
export FIELDWORK_RESTORE_PGPASS_FILE=/protected/fieldwork/restore.pgpass
```

Compose `file:` secrets are bind mounts. For that source type, Compose does
not remap the mounted file's UID, GID, or mode to the service user. Do not rely
on a Compose `uid`, `gid`, or `mode` declaration to make an operator-owned
`0600` file readable in a non-root container. On a Linux lab host where numeric
ownership is preserved through the container runtime, provision distinct source
files with the effective container identities and no group/other access:

```sh
# Run as the host administrator after writing each secret from a protected
# source. These commands contain no secret values.
install -d -m 0700 /protected/fieldwork
chown 999:999 /protected/fieldwork/init-password \
  /protected/fieldwork/app-password /protected/fieldwork/restore-password
chmod 0400 /protected/fieldwork/init-password \
  /protected/fieldwork/app-password /protected/fieldwork/restore-password
chown 10001:10001 /protected/fieldwork/app.pgpass \
  /protected/fieldwork/restore.pgpass /protected/fieldwork/admin-password
chmod 0400 /protected/fieldwork/app.pgpass \
  /protected/fieldwork/restore.pgpass /protected/fieldwork/admin-password
```

UID 999 is the PostgreSQL initialization user in the pinned image; UID 10001 is
the Fieldwork API, worker, restore, and administrator-bootstrap user. Verify
the effective mounted reads on the target host before deployment. If a desktop
file-sharing layer or user-namespace mapping cannot preserve these owners, do
not relax the files to world-readable mode. Use a reviewed managed-secret
backend or a reviewed root-only provisioning path that copies secrets into a
private application volume instead. This host did not run that check.

The pgpass files use PostgreSQL's five-field format
`host:port:database:user:password`. The application file contains the exact
application database entry:

```text
db:5432:fieldwork:fieldwork_app:APP_ROLE_PASSWORD
```

The restore file needs both the privileged database-creation connection and the
application role for the newly named target database. `*` is intentional for the
fresh `fitbit_restore_*` target name:

```text
db:5432:postgres:fieldwork_restore:RESTORE_ROLE_PASSWORD
db:5432:*:fieldwork_app:APP_ROLE_PASSWORD
```

`APP_ROLE_PASSWORD` must be the same secret in `app-password`, `app.pgpass`, and
the `fieldwork_app` line of `restore.pgpass`; `RESTORE_ROLE_PASSWORD` must match
`restore-password`. A literal colon or backslash in any password must be escaped
as `\:` or `\\` in pgpass. Create these contents through the protected host
secret workflow rather than putting a password in a shell argument or repository
file.

The initializer creates a non-superuser application role and a separate
privileged restore role. The API and worker receive only the application pgpass
file; database passwords do not appear in arguments or logs. The container
entrypoint stages a private pgpass file before it starts an application command.

On a new lab host, initialize volume ownership once before starting non-root
services. This maintenance action runs as root only to set the named-volume owner
and private permissions; API and worker subsequently run as UID/GID 10001:

```sh
docker compose -f deploy/compose.yaml --profile maintenance run --rm volume-init
docker compose -f deploy/compose.yaml up -d db
```

Migrations, administrator bootstrap, backup, and restore are separate
maintenance commands. Ordinary `up` does not migrate or seed. Before running
one of these commands, set the operation-specific inputs; inactive maintenance
services do not require them merely because Compose parses the file:

```sh
# One-time migration after the database reports healthy.
docker compose -f deploy/compose.yaml --profile maintenance run --rm migrate

# One-time administrator creation. The wrapper reads the password file through
# stdin and rejects the empty committed placeholder before opening the database.
export FIELDWORK_ADMIN_EMAIL=admin@lab.example
export FIELDWORK_ADMIN_PASSWORD_FILE=/protected/fieldwork/admin-password
docker compose -f deploy/compose.yaml --profile maintenance run --rm bootstrap-admin

# Only after migration and administrator bootstrap have succeeded.
docker compose -f deploy/compose.yaml up -d api worker web

# Quiesce API and worker together, then supply a real immutable revision.
docker compose -f deploy/compose.yaml stop api worker
export FIELDWORK_APPLICATION_REVISION=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
docker compose -f deploy/compose.yaml --profile maintenance run --rm backup \
  /opt/fieldwork/deploy/container-backup.sh backup-identifier
# Restart only after the backup result is retained.
docker compose -f deploy/compose.yaml up -d api worker

# Restore only a retained backup into a new database and new storage root.
docker compose -f deploy/compose.yaml --profile maintenance run --rm restore \
  /opt/fieldwork/deploy/container-restore.sh backup-identifier \
  fitbit_restore_rehearsal restored-storage
```

The hexadecimal revision above is only a shape example; use the immutable
revision built into the actual release. The restore service requires a restore
pgpass file and refuses overwrite targets in the same way as the native helper.
A lab must test volume backup/restore, Caddy certificate issuance, HTTPS, and
container health on its own target environment before relying on this package.

On this development host, no Compose plugin or Caddy binary was available.
Docker/Compose build, run, HTTPS, and container recovery were deliberately not
executed or installed. Static package tests are recorded in
[Validation](VALIDATION.md).
