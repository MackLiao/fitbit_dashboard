# Fitbit Research Workspace implementation plan

> **Current status:** This is the original staged plan. For executed evidence,
> remaining recovery/review work, and current mock-provider limits, see the
> [handoff](../../HANDOFF.md) and [validation record](../../VALIDATION.md).

> **For agentic workers:** Use superpowers:subagent-driven-development. Terra max implements each stage; Astra xhigh performs separate specification and quality reviews. The user approved execution and routine implementation decisions. Work locally without publishing.

**Goal:** Deliver a complete, usable local research application, meaningful automated tests, and a lab deployment package, with clearly labeled synthetic data and a mock Google provider.

**Architecture:** React/TypeScript/Vite web client, FastAPI modular application, separate durable worker, PostgreSQL, private typed Parquet storage for intraday observations. One origin in deployment. Real application accounts, access control, import/export jobs, and persisted data. Google credentials and actual Takeout samples are absent; those live validations remain explicit handoff items.

**Tech stack:** Python 3.11+, uv, FastAPI, SQLAlchemy 2, Alembic, psycopg, Pydantic settings, Argon2, PyArrow, httpx, pytest; React, TypeScript, Vite, CSS, Vitest and Playwright as appropriate. Pin resolved dependency versions in lockfiles. PostgreSQL 14 is available locally; deployment targets PostgreSQL 16+. Docker is unavailable locally, so native acceptance and unverified container execution are reported separately.

## Working conventions and contracts

- Backend in `backend/`, frontend in `frontend/`, operations in `scripts/` and `deploy/`, documentation in `docs/`. Python package `app`. API prefix `/api`.
- Opaque UUID entity identifiers; UTC instants and explicit original offsets/local dates. JSON dates ISO 8601. Never equate missing with zero. No public private-data directory.
- Session cookie authentication, hashed random session tokens, CSRF defense for cookie-authenticated writes, Argon2 passwords, invitation-only registration. Local demo mode may expose documented synthetic credentials only. Production refuses insecure defaults and demo seed.
- User can have multiple role memberships. Admin manages studies/accounts/jobs, but has no implicit health-data permission. Researcher access requires active study membership plus active, consented, sharing participant enrollment. Patient access requires record ownership. Queries and downloads recheck permissions. Researchers receive participant codes without names/emails.
- Patient uploads require an active eligible consented participation. Demo consent is explicitly a demonstration, never a claim of ethics approval. Withdrawal stops future collection/sharing; historical-data retention is clearly explained as awaiting real study policy.
- Jobs are persisted, leased/claimed safely by workers, recover expired leases, retry transient failures with bounds, and expose safe receipts. API does not start workers. Export authorizations rechecked at generation and download.
- Parquet partitions immutable by revision and published through transactional database indexes. Query code reads only authorized indexed files. Cross-source conflicts handled explicitly, not summed. Timestamp collisions alone do not establish equivalence.
- Mock fixture/archive contract is versioned `fitbit-research-export/v1`; do not call it validated Google Takeout. User can download a sample and upload it through real ingestion. Unsupported archives fail helpfully. ZIP traversal, symlinks, decompression limits, member count, malformed records validated.
- Demo seed has 100 participants and three years of daily synthetic summaries, with a selected small high-resolution window. UI/manifest state that summaries are synthetic and not calculated from a full raw history. Partial fixture sampling never presented as full native-resolution performance.
- Scope includes full patient, researcher, and admin flows, no legacy migration, CSV ZIP exports with manifest, source connect/disconnect/sync, study/access management, coverage and timeline visualizations, and operational docs.

## Stage 1 — foundation, accounts, and participation

**Files:** `backend/pyproject.toml`, `backend/uv.lock`, `backend/app/{main,config,db,models,security,access,schemas,api,cli}.py`, `backend/alembic/`, `backend/tests/`, `.env.example`, initial `README.md`.

1. Write meaningful failing integration tests on isolated PostgreSQL: invitation accept is single-use and time limited; valid login establishes a hashed session; wrong credentials denied; logout revokes; expired/inactive sessions denied; unsafe requests require CSRF and accepted origin. Test patient ownership, researcher study scope and withdrawal, and admin not receiving measurements implicitly.
2. Implement schema and migration: users, sessions, invitations, studies, memberships, participants, enrollments/versioned consent, audits; data/jobs models can be added in stage 2. Include DB constraints and transactional invite consumption. Seed initial demo accounts only through explicit CLI.
3. Implement `/api/health`, `/api/auth/{login,logout,me}`, `/api/invitations/accept`, `/api/admin/{studies,users,invitations,memberships}`, patient participation/share APIs, safe audit listing. Invitations return local UI acceptance URL/token once; stored hashed, never audit plaintext. Admins can revoke pending invitations; revoked links cannot be accepted. Manage memberships/active status and prevent unauthorized scope expansion. Session responses advertise patient workspace capability whenever a participant account exists, including after study withdrawal for own-data access. The overnight consent flow has explicit demonstration metadata and a server-known version, enabled only in nonproduction demo mode; real consent integration remains a launch gate.
4. Supply tests with real DB fixture driven by `TEST_DATABASE_URL`; refuse destructive tests against ordinary app DB. Native setup commands create database/schema intentionally. OpenAPI documents request/response shapes.
5. Run tests and self-review, commit. Astra spec review, fixes, then Astra quality review and fixes before next stage.

## Stage 2 — durable data pipeline and provider boundary

**Files:** `backend/app/{jobs,worker,storage,ingestion,providers,normalization}.py` (split into packages where useful), new models/migrations, `backend/tests/test_{ingestion,worker,providers,storage}.py`, `fixtures/`, `docs/data-contract.md`.

1. Red tests: archive safety and type validation; duplicate upload idempotency; cross-source overlap reconciliation; zero/missing distinction; offset/date boundary; sleep classic/staged/pending; lease recovery/retry; authorization revocation halts job publication; failed import doesn't publish partial current data.
2. Add source connections, raw uploads, jobs/leases, immutable partition revisions, daily summaries/coverage, sleep sessions/stages, provenance. Keep samples typed and batch operations bounded. Use source logical key plus content hash; duplicate equivalents dedup, deterministic precedence for conflicts with explicit lineage/quality flag. Preserve source revision and timestamps.
3. Implement synthetic archive adapter and mock provider using the same normalized contract. Patient endpoints: sample archive download, multipart upload, import history/job receipt, connect mock, disconnect, sync now/status. Scheduled worker enqueues due mock connections, rechecks enrollment on fetch/publication, stops disconnected/revoked sources.
4. Implement a real Google Health v4 adapter/config boundary using current official schema and controlled HTTP tests, disabled until configuration; no fake live success. Exact live OAuth coverage documented; source tokens encrypted if supported, otherwise clearly unavailable. Prefer explicit unavailable real mode over any silent fallback to mock.
5. Archive processing validates fully/stages revisions then atomically publishes; worker supports CLI once/drain/loop and durable retry. Cancellation/failed work never grants file access.
6. Add sample fixture generator without PHI. Data mapping documentation lists limitations and normalization/reconciliation/time rules. Run tests, commit, stage reviews.

## Stage 3 — research queries, exports, and realistic demo

**Files:** `backend/app/{research,exports,demo}.py`, API routers, migration/index updates, `backend/tests/test_{research,exports,demo}.py`, `scripts/benchmark.py`.

1. Red tests for forbidden cross-study list/detail/query, independent admin denial, withdrawn participants, query range/point limits, export scope changes before generation/download, ZIP manifest integrity, CSV formula injection on identifiers, reproducible revision selection.
2. Research endpoints: studies, coded participant directory, metric-specific date coverage, daily step/HR/sleep aggregates, day intraday observations, sleep sessions/stages, comparison summaries, export creation/list/status/download. Patient uses same query service restricted to self. Response includes units, time basis, source/resolution, synthetic labels, gaps/availability.
3. Server bounds query days/participants/returned plot points and provides aggregates where necessary. Download sample detail without scanning unbounded data. Coverage = observed records, not inferred wear/adherence.
4. Durable export worker streams permitted source-resolution CSVs or daily aggregates into ZIP with manifest: filters, participant codes, measures, units, missing-data conventions, time zone and offsets, exact partition revisions, summary/sleep versions, provenance and calculation version. Include separate sleep sessions and stage files. Recheck all scopes at download. Temporary files private.
5. Seed 100 participants, three years of daily summary/coverage rows, plus selected intraday and sleep-stage windows; demo patient/researcher/admin and second study denial fixture. Idempotent seed. Show available range and demo account credentials. Measure seed/query/export workload and record actual scale/timings without extrapolating to billions of rows.
6. Run tests and stage reviews.

## Stage 4 — complete web experience

**Files:** `frontend/package.json`, lockfile, `src/{main,App,api,types}.tsx` as appropriate, `src/components/`, `src/pages/{patient,researcher,admin}/`, `src/styles.css`, frontend tests.

1. Build typed client against actual OpenAPI; session boot/login/logout/invitation acceptance; explicit workspace switch only among allowed roles. Handle API errors and session expiry. Browser never stores credentials/tokens in persistent localStorage.
2. Visual system: warm off-white background, crisp dark ink, teal accents, large readable typography, thin borders, sidebar, clear page hierarchy; use original code-native charts/icons. Responsive navigation, labeled controls, focus styles, text statuses, empty/loading/failure states. No placeholder links or fake buttons.
3. Patient overview with personal trends and contribution status, my-data date/intraday/sleep visualizations, real upload with downloadable sample and receipt polling, mock source connect/disconnect/sync, study sharing and withdrawal with clear consequences.
4. Researcher persistent study/date controls, metric coverage grid, participant table/filter/detail, aligned daily/intraday/stage timelines, comparison of selected participants with descriptive statistics, and export builder/status/download. Display gaps, units and aggregation. Large studies paginate or limit rendering intelligibly.
5. Admin studies create/manage, invitation creation/copy link, people/study role assignments and active status, jobs/retry where authorized, audits. Keep identifiers out of researcher-only responses.
6. Test useful interactions and permission error/session states; run TypeScript/build. Review specification then quality. Main agent browser checks desktop/mobile actual workflows and asks implementer to correct concrete issues.

## Stage 5 — operations, integration acceptance, and handoff

**Files:** `scripts/{dev,stop,test,bootstrap,backup,restore}.*`, `deploy/{compose.yaml,Dockerfile.api,Dockerfile.web,Caddyfile}`, `docs/{OPERATIONS,SECURITY,VALIDATION,HANDOFF}.md`, `.env.example`, README, integration acceptance tests and browser walkthrough evidence.

1. Repeatable native launcher with separate API/worker/web and isolated local PostgreSQL. No unrelated service modifications. Explicit local mock mode, demo seed, and process logs/PIDs in ignored private directory. Scripts safely quote space-containing paths and fail helpfully on dependencies.
2. Container lab package: web/reverse proxy, API, worker, PostgreSQL, private volumes, migrations/bootstrap, health checks, no public DB, non-root application containers, configurable public origin/TLS. Live launch disabled until required configuration; no demo production seed. No actual remote deployment.
3. Document backup + restore of DB and private files together, test a local snapshot restore into separate database/storage, operational user creation/invitations, key rotation/config, resource sizing uncertainty, Google setup and consent/retention gates. Avoid medical or compliance certification claims.
4. Integration tests exercise patient sample upload → worker → researcher query → CSV manifest download, disconnect/withdrawal access denial, admin invitation → account accept. Use the available in-app browser for real chart/workflow QA at desktop and phone width, keyboard/error states; document this as a browser walkthrough rather than claiming an unrun standalone browser test suite. Capture screenshots for handoff. Run backend tests, frontend build/tests and acceptance against actual services.
5. Operations spec and independent quality gates close before the additional Stage6 below. Final integration and handoff follow Stage6.

## Stage 6 — requested frontend design refinement

Apply the user-invoked design skill contextually using official Carbon React, local Plex fonts, semantic light/dark themes, consistent type/forms/statuses, responsive navigation and keyboard access across all roles and auth. Preserve identity, routes, fields, consent and all data/session behavior. Follow [the detailed plan](2026-09-20-design-system-refinement.md) with a fresh Terra max implementer, Astra xhigh specification review, then independent Astra xhigh quality review.

## Final integration and handoff

After Stage5 and Stage6 gates, conduct a fresh Astra integrated review, fix material findings, and rerun affected checks. Record measured results and all unverified items. Leave runnable application and concise README with demo credentials and commands. Make a local final commit, integrate finished branch into project root safely, preserve worktree unless cleanup is safe. No push or publication.

## Progress

- [x] Stage 1 implementation (a6f089a, e5efa7d, 60c48db; 27 PostgreSQL tests; whole-backend Ruff and format pass)
- [x] Stage 1 spec / quality reviews (independent Astra approvals; concurrent consent/sharing/withdrawal regression fixed and re-reviewed)
- [x] Stage 2 implementation / spec / quality (a852ba0; 97 PostgreSQL tests; independent specification and quality approvals)
- [x] Stage 3 implementation / spec / quality (cb9061b; 130 backend tests; independent specification and quality approvals)
- [x] Stage 4 implementation / spec / quality (8e1ff9d; 56 frontend tests and 20 independent reviewer probes; both Astra approvals, typecheck/build/frozen lock pass; backend 132 tests plus fresh-seed UTC duration check)
- [x] Stage 5 implementation / spec / quality (f787575; both independent approvals, focused descriptor/locking regressions; full native gate and second recovery at6ce2da4)
- [x] Stage 6 frontend design refinement / spec / quality (cadb114; both independent approvals, 72 frontend tests, 20 adapted critical probes, four specification probes, typecheck/build/frozen lock)
- [x] Final integrated review and verified handoff (code `481aa190`; safe main-checkout integration, fresh bootstrap/seed, 169 backend and 81 frontend tests, four-role HTTP and actual browser acceptance; see HANDOFF and VALIDATION)

## Evidence policy

Record commands and real outcomes. Never claim container run, live Google sync, real Takeout validation, institutional approval, full-scale raw-data benchmark, or remote deployment without performing it. Mock external data does not relax application authorization or data-integrity requirements. User approval is already given for this local build and routine changes; no further design gate is needed.
