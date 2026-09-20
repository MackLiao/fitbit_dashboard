# Stage 5 Operations Implementation Plan

> **Current status:** Implementation, native recovery and both independent review
> gates are complete at `f787575`. Validation distinguishes the full gate and second
> recovery at `6ce2da4` from the final focused descriptor correction. Stage6 and final
> integrated/main-checkout handoff follow separately.

> **For agentic workers:** This plan is executed in the dedicated `build/fresh-platform` worktree. The user has approved execution and explicitly waived a further design gate. Tasks use test-first changes and are reviewed before final integration.

**Goal:** Make Fieldwork locally runnable and recoverable without touching a shared PostgreSQL service, and provide a guarded lab deployment package.

**Architecture:** A small native shell entrypoint resolves its checkout, creates an owned PostgreSQL cluster and private runtime state under `.local/stage5-native`, then delegates process identity checks and snapshot inventory validation to standard-library Python helpers. FastAPI exposes liveness separately from database-and-migration readiness. The lab package has a PostgreSQL 16 service, non-root API/worker, and Caddy serving the built React app with same-origin `/api` proxying.

**Tech stack:** Bash, Python 3.11 standard library, FastAPI, SQLAlchemy, Alembic, PostgreSQL 14 native rehearsal, Docker Compose/Caddy configuration, pytest, Vitest/Vite.

---

### Task 1: Readiness and secret-safe administrator bootstrap

**Files:**
- Modify: `backend/app/api/health.py`, `backend/app/schemas.py`, `backend/app/cli.py`
- Test: `backend/tests/test_stage5_operations.py`

- [x] Write a readiness test that proves `/api/health` stays process liveness while `/api/ready` requires an available database at migration `20260919_0008` and has a path-free failure body.
- [x] Write a CLI test that proves `bootstrap-admin` accepts a password from stdin and rejects the legacy password argument.
- [x] Implement the smallest readiness query and stdin/environment/prompt password resolver that satisfies those tests.
- [x] Run the focused backend tests, then format and lint the changed backend files.

### Task 2: Owned native runtime command surface

**Files:**
- Create: `scripts/fieldwork`, `scripts/runtime.py`
- Test: `backend/tests/test_runtime_manager.py`

- [x] Write a subprocess test that starts a harmless child, records its PID/start time/command/CWD, stops only a matching identity, and refuses an altered identity.
- [x] Implement the runtime helper with atomic private metadata and no port-killing or broad process matching.
- [x] Implement `bootstrap`, `start`, `dev`, `status`, `stop`, and `test`; set caches, data, logs, metadata, and PostgreSQL data/WAL below `.local/stage5-native`; bind only the isolated native ports.
- [x] Run the command help/status checks from a directory outside the checkout before using the launcher for the rehearsal.

### Task 3: Consistent private backup and fresh-target restore

**Files:**
- Create: `scripts/backup.py`
- Modify: `scripts/fieldwork`
- Test: `backend/tests/test_backup_inventory.py`

- [x] Write a test that rejects symlinked or escaping inventory entries and detects a changed file digest before installation.
- [x] Implement a private inventory with file/dump hashes, UTC creation time, application/schema revisions, mode-preserving copies, and no live PostgreSQL-directory copying.
- [x] Require an explicit, fresh `fitbit_restore_*` database and fresh named storage root; validate every digest before restoring and verify schema/reference files after restoration.
- [x] Run unit coverage for inventory validation and use the native rehearsal to measure a real dump/restore and authorized query/export-manifest comparison.

### Task 4: Full application boundary acceptance

**Files:**
- Create: `backend/tests/test_stage5_acceptance.py`

- [x] Write one isolated PostgreSQL-backed flow that performs patient sample upload, worker processing, researcher query, generated ZIP/manifest download, source disconnect, withdrawal/revocation denial, and admin invitation/account acceptance.
- [x] Run it first as a red test, then keep implementation changes limited to any verified operational gaps.

### Task 5: Lab package and handoff documents

**Files:**
- Create: `deploy/{compose.yaml,Caddyfile,Dockerfile.api,Dockerfile.web,container-bootstrap-admin.sh,container-migrate.sh,initdb/01-create-app-role.sh}`, `.dockerignore`, `docs/{OPERATIONS,SECURITY,VALIDATION,HANDOFF}.md`
- Modify: `README.md`, `.env.example`, `.gitignore`

- [x] Add a PostgreSQL 16 lab topology with a non-superuser application role, one-time migrations/admin bootstrap, secret-file placeholders, private volumes, no published database port, and non-root API/worker/Caddy processes.
- [x] Set HTTPS, no-referrer, no access-log token capture, and a CSP that permits React inline style attributes while restricting scripts to same-origin files.
- [x] Statically inspect image contexts, lockfile references, Compose services, production guards, and shell syntax. Record container execution as unexecuted because no engine is available.
- [x] Document exact native commands, evidence, dataset limits, recovery limitations, live-provider limits, and pending root/browser work without claiming it was performed.

### Task 6: Native recovery rehearsal and full verification

**Files:**
- Modify: `docs/VALIDATION.md`, `docs/HANDOFF.md`, `README.md`

- [x] Bootstrap the isolated Stage 5 PostgreSQL 14 instance on `56441`, API on `8010`, and Vite on `5180`, after rechecking the coordinator-owned service registry.
- [x] Verify fresh demo counts and the March 8 daily/detail 360-minute agreement; generate an export artifact, create a backup, restore it into a fresh database/storage root, and compare its manifest/revision through an authorized application query.
- [x] Run the full backend, frontend, static, and command-surface checks; record actual timings and outputs.
- [x] Preserve evidence, leave the source rehearsal available for coordinator review, self-review the diff, and commit the complete Stage 5 implementation without pushing.
