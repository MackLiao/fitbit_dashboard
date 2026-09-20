# Local and lab operations direction

> **Current status:** This is the historical Stage 5 brief. See the
> [handoff](../HANDOFF.md), [operations guide](../OPERATIONS.md), and
> [validation record](../VALIDATION.md) for the implemented command surface,
> evidence, and remaining recovery/review work.

This is a Stage 5 implementation brief. It does not claim that launchers, containers, or recovery have been tested yet.

## Native demonstration

Provide a small command surface: bootstrap dependencies and local database, start services, inspect status, stop owned services, run verification, create a consistent backup, restore into a fresh target. Commands must work from a checkout path containing spaces and locate the checkout independently of the caller's current directory. Use an ignored private `.local/` directory for database state, runtime configuration, private data, logs and service metadata.

Use a dedicated PostgreSQL cluster for this project. Bind it only to a private local socket or loopback, and avoid altering Homebrew's shared service. Store and validate the exact data directory, port and process identity. Starting twice is harmless or produces a clear already-running result. Stopping must target only the recorded processes after checking identity; do not broadly kill ports or process names. A stale PID file alone does not prove ownership.

Keep Unix-socket paths short and validate their platform limit: the active worktree plus `/.local/postgres/socket/.s.PGSQL.56439` is already 105 characters. A shorter `.local/run` socket directory fits this checkout; a portable launcher should handle longer checkout paths with an owned short temporary socket directory or explicit loopback configuration. Database dump/restore clients must be compatible with the server version; the native PostgreSQL 14 rehearsal does not verify PostgreSQL 16 container execution.

API, worker and Vite are separate processes. The API must become ready only after its configured database is reachable and migrated. The worker must share the API's database, private storage and mode settings. Seed explicitly during bootstrap, never on import/startup, and preserve existing sharing/withdrawal decisions during an idempotent re-bootstrap. Initial bootstrap may seed the agreed 100-person, three-year synthetic dataset; subsequent starts should be fast.

The existing `/api/health` is a process-liveness response and does not query the
database. Add a distinct readiness check, or deliberately extend the contract,
so launchers and container checks verify database connectivity and the expected
migration head before declaring the service ready. Readiness failures must not
return connection credentials or private filesystem paths.

Use existing project lockfiles. Discover suitable runtime binaries with clear override variables, then documented environment-specific fallbacks. Current build host has uv, Python 3.11.12, PostgreSQL 14.18 and a bundled Node 24.19 runtime; avoid baking personal absolute paths into the portable lab configuration. Leave logs readable for diagnosis but do not log session, invitation or source tokens. Bind the demonstration web/API only to loopback.

Keep substantial temporary files and package caches on the workspace volume as
well: use owned `.local/` locations for pytest artifacts, benchmark files, uv
and pnpm caches where needed. The build encountered an actual system-volume
space limit when PostgreSQL WAL lived under `/private/tmp`; its full-seed
verification was rerun with the database on `/Volumes/Workspace`. A short
temporary socket directory is fine, but the database data directory and WAL
must remain with the project. Report insufficient space before bulk setup,
and do not clean unrelated system files or services.

## Lab package

Ship a Compose package for PostgreSQL 16+, API, worker and a web/reverse-proxy service with configurable HTTPS hostname. Build the frontend once and serve its static assets with a same-origin `/api` proxy. Private database and source/normalized/export volumes are never mounted into the public static directory. Do not publish the database port. Run application services as a non-root user; explicitly document any required writable volume ownership.

Separate one-time migrations and administrator bootstrap from ordinary startup. Production rejects demonstration seeding and insecure cookies/origins. Configure secrets outside version control and keep sample values visibly placeholders. A production package can be prepared without claiming that institution-specific consent or live OAuth has been completed. Document these launch dependencies next to the configuration steps.

The current host has no working container engine. Validate configuration and Dockerfile consistency where possible, but identify container build/run as unexecuted unless a runtime actually becomes available. Native verification is separate evidence. Do not install a new container system, publish an image, configure a public tunnel, or deploy remotely as part of this local deliverable.

## Consistent recovery rehearsal

Quiesce API and worker together. Capture a PostgreSQL dump plus a private-file snapshot as one backup with application revision, schema revision, creation time, dump digest and file digests. Avoid copying a live PostgreSQL data directory as the portable database backup. Reusable relative paths in database metadata must resolve under the selected storage root after restore.

Treat backup and restore inputs as private data: refuse symlinks or escaping
paths in inventories, keep snapshot directories private, and validate all
digests before installing a restore. Do not overwrite the original database or
storage as part of a recovery rehearsal.

Restore only into a new, explicitly named database and private storage directory. Refuse accidental overwrite by default. Validate snapshot digests before restoration, run schema compatibility checks, verify referenced files exist and match expected hashes, and perform a permitted query against restored data. Include retained `SourceObservationSnapshot` files as well as raw contributions, canonical dataset partitions, and generated export artifacts: losing source candidates are needed to reconcile later revisions correctly. Compare a representative export manifest or dataset revision and record the measured result. Keep the original working demonstration intact.

After testing, document the exact native commands, local URL, synthetic accounts, dataset size, measured query/export timings and evidence paths. Provide concise operational guidance for backup scheduling, encrypted destinations, retention, credential rotation, HTTPS and institutional consent configuration without asserting certification or production validation.

## Final repository and running state

The implementation is in `build/fresh-platform` under `.worktrees/fresh-build`. Once all reviews and checks pass, integrate it into the clean project-root `main` checkout with a safe fast-forward. Do not push or publish. Recreate or relocate ignored runtime state deliberately so the root checkout's documented commands work. Leave a usable local app running, with an exact stop command. Stop the temporary test cluster and the session's idle-sleep override when no longer needed. Preserve useful screenshots and validation evidence; remove only clearly owned disposable artifacts.
