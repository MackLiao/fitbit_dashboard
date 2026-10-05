# Fieldwork

Fieldwork is a research dashboard for Fitbit studies, with a local synthetic demo. It
has a React patient, researcher, and administrator interface; a FastAPI API;
PostgreSQL; private file storage; and a separate durable worker. It was built
fresh for this workspace: no legacy database or application was migrated.

The supported local demonstration is synthetic. It accepts only the documented
`fitbit-research-export/v1` ZIP fixture and provides a visibly mock source.
The opt-in Google integration supports personal account connections, encrypted
refresh grants, versioned study consent, background history collection and
patient controls. See [Google setup](docs/GOOGLE_HEALTH_SETUP.md) before enabling
it on a non-demo installation. Live in-app authorization remains to be verified;
real Google Takeout archives are unsupported.

## Run the local demonstration

For this prepared machine, [the handoff](docs/HANDOFF.md) includes the running URL,
demo accounts, host binary selection and verified restart commands.

From any directory, invoke the native command with its absolute checkout path
or change to the checkout root. It finds its own checkout and keeps all runtime
state below that checkout's ignored `.local` directory.

```sh
/path/to/fieldwork/scripts/fieldwork bootstrap
/path/to/fieldwork/scripts/fieldwork start
/path/to/fieldwork/scripts/fieldwork status
```

`bootstrap` explicitly installs locked dependencies, creates a dedicated local
PostgreSQL cluster, runs migrations, and idempotently seeds the synthetic demo.
`start` only starts an already bootstrapped API, worker, and Vite server; it does
not migrate or seed. `dev` performs both steps. The default loopback addresses
are web `http://127.0.0.1:5180`, API `http://127.0.0.1:8010`, and PostgreSQL
`127.0.0.1:56441`. They are separate from ordinary local services.

The readiness endpoint is `/api/ready`. It reports ready only when PostgreSQL
is available and its complete Alembic revision set is the expected head; it
returns safe errors and `Cache-Control: no-store` otherwise. `/api/health` is a
lighter liveness endpoint.

See [Operations](docs/OPERATIONS.md) for prerequisites, portable binary
overrides, the complete command surface, recovery, and the separate lab package.
Use [Security](docs/SECURITY.md) before configuring any non-demo environment.

## Synthetic local accounts

The explicit demo seed creates a primary `DEMO` study and a separate secondary
fixture. These local demonstration accounts use `fieldwork-demo-only`:

| Workspace | Account | Use |
| --- | --- | --- |
| Administrator | `admin@example.test` | Study, invitation, audit, and operations views |
| Researcher | `researcher@example.test` | Primary `DEMO` study and coded participant views |
| Patient | `patient@example.test` | Their own charts, synthetic upload, and mock source |
| Secondary researcher | `researcher-secondary@example.test` | Separate fixture only |

An administrator role alone does not grant participant-health access. A
researcher needs current membership in the requested study and an eligible,
consenting, actively sharing enrollment. A patient continues to own and read
their own data after withdrawing from a study.

The seed contains 100 primary participants over 1,096 dates, from 2023-03-09
through 2026-03-08, plus one secondary fixture participant. It has 327,243
current daily summary rows. Detailed synthetic observations are intentionally
limited to the first five participants for March 2–8, 2026: 6,510 step and
heart-rate observations, 35 sleep sessions, and 140 stages. This is not a
claim of three years of native device-resolution data. The supplied sample and
mock data use March 9, 2026 so they do not overwrite that seeded detail window.

For `P-DEMO-001` on March 8, the daily and detailed **asleep** value is 360
minutes. A sleep session can have additional awake stages, so its total elapsed
stage time is not the `asleep_minutes` value. The exact archive and time rules
are in [the data contract](docs/data-contract.md).

## What the application does

Patients can view their own daily, intraday, and sleep data; upload the
synthetic ZIP; inspect durable import receipts; and connect, synchronize, or
disconnect the mock source. Researchers can work with coded participant lists,
coverage and cohort filters, daily trends, available intraday data, sleep
sessions/stages, and queued CSV ZIP exports with manifests and dataset
revisions. Administrators can manage studies, invitations, and operational/audit
views. Invitation links are local one-time links; no email delivery service is
configured.

Private raw uploads, retained source candidates, canonical Parquet partitions,
and generated export artifacts are stored outside version control. The worker
uses the ordinary parser, authorization, normalization, and immutable
publication path for synthetic uploads and mock jobs.

## Validate and recover

Run the full native gate with:

```sh
/path/to/fieldwork/scripts/fieldwork test
```

It runs PostgreSQL-backed backend tests, Ruff format/lint, frontend tests,
typechecking, and the production frontend build against the launcher's isolated
test database. It does not use SQLite or an arbitrary database name.

Create and rehearse a private backup only with the explicit commands below;
the launcher safely quiesces its verified API and worker together and restores
only into a new `fitbit_restore_*` database and new storage root:

```sh
/path/to/fieldwork/scripts/fieldwork backup rehearsal-20260919
/path/to/fieldwork/scripts/fieldwork restore rehearsal-20260919 \
  fitbit_restore_rehearsal restored-storage
```

The backup copies a PostgreSQL dump and every private file, including retained
files no longer pointed to by a current dataset, records hashes and permissions,
and validates every hash before a restore installs anything. See
[Operations](docs/OPERATIONS.md#backup-and-restore) for constraints and the
recovery procedure.

[Validation](docs/VALIDATION.md) separates executed application/browser/native
evidence from planned or unexecuted work. [Handoff](docs/HANDOFF.md) records
the current delivery state, scope, and browser approval limits.

## Boundaries

The demonstration consent record is nonproduction only. It is not institutional
consent, study approval, medical advice, a clinical device, or a compliance
certification. Before any real-participant use, the lab needs its own approved
consent, withdrawal, retention, identity, credential, deployment, and real-data
integration processes. The Caddy/PostgreSQL container package is supplied for a
lab to validate; container build/run, public HTTPS deployment, and container
recovery have not been executed on this host.
