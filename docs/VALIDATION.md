# Validation record

This record separates executed evidence from planned work. A command or browser
walkthrough is not treated as passed merely because it appears in a plan.

## Reviewed application baseline

The fresh backend and frontend work reached independent Stage 1–4 reviews before
operations work began. The recorded Stage 4 approval is `059cf22`; application
head `8e1ff9d` had 56 shipping frontend tests, 20 preserved probes, TypeScript,
Vite production build, frozen-lockfile, and diff checks independently exercised.
The backend review recorded 132 tests and a fresh isolated seed regression at
`b11004c`, including March 8 daily and detailed asleep values of 360 minutes.
Review details are retained in `docs/review-log.md` and the local coordinator
evidence file.

The historical benchmark report at
[`docs/research/2026-09-19-stage3-benchmark.md`](research/2026-09-19-stage3-benchmark.md)
is preserved context, not current Stage 5 proof. It predates the corrected
March 8 sleep calculation and must not be used to claim fresh-code agreement.

## Executed browser evidence before Stage 5

A real API/worker/PostgreSQL browser walkthrough exercised patient, researcher,
and administrator workspaces: normal login/logout, synthetic upload and duplicate
receipt, malformed archive error, worker receipts, mock connect/sync/disconnect,
consent, invitation acceptance, research search/coverage/query/export controls,
and authorized ZIP download inspection. It was not an automated Playwright suite.

At the reviewed frontend head, the normal patient sign-out then researcher sign-in
walkthrough passed, and the stable viewport checks recorded readable compact
research and patient charts. Fresh final-root browser screenshots and acceptance
are recorded in the final integration section below. These earlier walkthroughs
are separate evidence;
padded/intermediate captures are not final presentation evidence.

Automatic approval review rejected two optional browser mutations: assigning
`researcher@example.test` to the temporary `BROWSER-QA` study and revoking that
study's `browser-revoked@example.test` invitation. Neither was executed or
retried. Expanded withdrawal browser QA also remains unexecuted. Isolated
automated authorization tests remain valid boundary evidence for those cases.

## Executed Stage 5 native runtime evidence

On 2026-09-19, the isolated Stage 5 native rehearsal used a dedicated PostgreSQL
14 cluster on loopback port 56441, API 8010, and Vite 5180. It did not stop or
modify the coordinator-owned API, worker, web, database, benchmark, or private
files. The native status command validated the recorded owned process identities
and reported API readiness at `/api/ready` with HTTP 200, `Cache-Control:
no-store`, and expected schema revision `20260919_0008`.

The fresh seed was read directly from that isolated database before application
writes: 100 primary and one secondary fixture participant; baseline
2023-03-09 through 2026-03-08; 327,243 current daily rows; 6,510 raw step/heart
rate observations; 35 sleep sessions; and 140 stages. `P-DEMO-001` March 8 had
daily sleep `360.0000` and application-visible asleep detail `360.0000`. The
sleep record has awake stages, so all stage time is 480 minutes and is not the
asleep measurement.

The coordinator's read-only four-role HTTP check passed at 23:42:33 UTC against
the fresh API: readiness 200; the `DEMO` researcher saw 100 coded participants
and the complete history; researcher and patient both saw March 8 daily/detail
asleep 360; mock was available and live Google unavailable; admin and secondary
researcher were denied primary health data; all four sessions logged out and then
received `/api/auth/me` 401. Its initial failure selected the first patient daily
row even though that endpoint returns all metrics; selecting the `sleep` row
passed without an application change. Evidence is retained privately as
`.local/coordinator-stage5-http-20260919.json`.

The complete focused Stage 5 operations suite passed 17 tests in 3.43 seconds.
It covers readiness, password input and redaction, runtime identity and
symlink-safe metadata/log/launcher roots, the disposable occupied-port guard,
backup inventory/digest checks, configurable Vite proxy behavior, recovery
rehearsal refusal paths, and the isolated PostgreSQL boundary test. That
boundary test exercised sample upload and worker,
researcher query and ZIP manifest, mock disconnect denial, withdrawal/revoked
export denial, and invitation/account acceptance. Its withdrawal runs only in a
disposable pytest schema and does not alter the primary demonstration.

After the later independent lifecycle review reproduced concurrent service
admission and backup/start races, current-source probes were rerun in fresh
ignored fixtures. The concurrent-start probe admitted one tracked child and
ordinary stop removed it; the backup/start probe kept the concurrent start
blocked until its snapshot completed. Eight focused lifecycle tests passed in
9.14 seconds, including lock release after failure, independent runtime roots,
read-only status, and deferred SIGTERM release. The broader Stage 5 operations
selection then passed 30 tests in 10.67 seconds. Its private current-source
probe records are under `.local/stage5-quality-current-probes/` and its test
evidence is under `.local/stage5-quality-fix-evidence/`.

## Full native gate

An earlier native gate passed 149 backend tests in 89.58 seconds, Ruff format
across 67 files, Ruff lint, 18 frontend test files with 57 tests, TypeScript
typecheck, and a Vite production build. Its recovery candidate was
`84f87a28871ee7470df83caea5be15c4ff502589`; the one-line post-gate atomic
backup-metadata hardening was covered by the focused suite and the first native
rehearsal below.

After the PostgreSQL-log and lifecycle serialization corrections, the complete
native `scripts/fieldwork test` gate was rerun for code candidate
`6ce2da4b793bf8bb48544e152996efcf74e0d58e`. It passed 164 backend tests in
79.30 seconds, Ruff format across 67 files, Ruff lint, 18 frontend test files
with 57 tests, TypeScript typecheck, and a Vite production build. The command
uses locked dependencies and private uv/pnpm caches; its current private log is
`.local/stage5-quality-fix-evidence/full-native-gate-current.log`.

### Post-gate descriptor-handshake correction

Quality re-review found one pre-spawn handshake failure after the lifecycle
correction: with inherited descriptors 3 through 6, a newly allocated pipe
could use descriptor 9 for its writer while the wrapper moved its reader onto
that same descriptor. The correction saves any pre-existing descriptor 9 before
pipe allocation and moves a colliding writer before installing the reader.

The focused regression exercised the usual descriptor layout, inherited 3
through 6, and an already-open descriptor 9; each child read and closed its
one-use token successfully. A separate isolated probe confirmed that a
pre-existing descriptor 9 was restored after the child exited. Fresh copies of
the descriptor, concurrent-admission, and backup/start race probes passed under
`.local/stage5-quality-fd-fix-green3/`; the lifecycle/native-command suite passed
24 tests in 10.71 seconds. The preserved red reproduction is under
`.local/stage5-quality-fd-fix-red/`.

This correction occurs before a protected native command is spawned. It did not
change the snapshot, restore, or application-data algorithms, so it did not
repeat the already-recorded full gate or real recovery rehearsal. Those results
remain the evidence for candidate `6ce2da4b793bf8bb48544e152996efcf74e0d58e`.

## Committed-candidate integration and recovery

At 00:21:12 UTC, the committed Stage 5 source completed a real HTTP integration
run against its dedicated API, worker, PostgreSQL cluster, and private storage.
The patient sample upload returned 202 and its worker job succeeded; a primary
`DEMO` researcher queried `P-DEMO-001` for 2026-03-09, created a daily export,
and downloaded its ZIP. The ZIP contained `daily.csv` and an
`fieldwork-export/v1` manifest. Its SHA-256 was
`bdb986e1416afc029ecaa240214f1df98513ed00b21252ff5faf5abeb8e32abf` and its
size was 1,990 bytes. A mock source then disconnected and rejected a sync with
409; patient and researcher sessions both logged out and received `/api/auth/me`
401. Safe evidence is private at `.local/stage5-native/evidence/native-integration.json`.

The explicit native backup command quiesced only the verified Stage 5 API and
worker, then restarted them. Backup `stage5-rehearsal-20260920`, created at
`2026-09-20T00:21:45.623949+00:00`, records the committed candidate revision,
complete schema revision `20260919_0008`, a 29,342,391-byte custom PostgreSQL
dump, and 95 private files. Restore into the fresh
`fitbit_restore_stage5_rehearsal` database and fresh
`stage5-restored-20260920` storage root verified every backup hash before
installation and then validated 91 database file references. The restored private
root contains all 95 snapshot files with private permissions.

The native recovery verifier then opened authorized source and restored
applications, confirmed the expected schema, compared the representative query,
full export manifest, and downloaded ZIP digest, and wrote a passing safe record
at `.local/stage5-native/evidence/recovery-rehearsal.json`. The source database,
restored database, source storage, restored storage, backup, and evidence remain
intact for review. Native PostgreSQL 14 evidence does not validate the unexecuted
PostgreSQL 16 container package.

### Serialized-operation correction recovery

At `2026-09-20T01:38:43.564153+00:00`, the updated native backup command ran at
candidate `6ce2da4b793bf8bb48544e152996efcf74e0d58e`. It acquired the runtime
operation lock before backup preflight, quiesced only its verified Stage 5 API
and worker, created `stage5-locking-rehearsal-20260920`, and restarted those
services. The snapshot records the sole expected schema revision, a
29,342,819-byte custom PostgreSQL dump, and 95 private files.

Restore into the distinct `fitbit_restore_stage5_locking_20260920` database and
`stage5-restored-locking-20260920` storage root completed after every snapshot
hash had been checked and validated 91 stored-file references. A separate
authorized source/restored rehearsal compared the representative query and full
export manifest. A final read-only verifier confirmed every snapshot and restored
file hash, expected revisions in both databases, all 91 references in each
database, ZIP integrity, and the same 1,990-byte export SHA-256
`bdb986e1416afc029ecaa240214f1df98513ed00b21252ff5faf5abeb8e32abf`.

The new backup, restore, source, prior backup, prior restore, and all evidence
remain intact. Private records are
`.local/stage5-quality-fix-evidence/native-backup-locking.log`,
`.local/stage5-quality-fix-evidence/native-restore-locking.log`,
`.local/stage5-native/evidence/recovery-rehearsal-locking.json`, and
`.local/stage5-quality-fix-evidence/recovery-verification-locking.json`.
This remains native PostgreSQL 14 evidence only; it does not validate the
unexecuted PostgreSQL 16 container package.

## Lab package static validation

The package has static tests for the PostgreSQL 16.15 topology, no published
PostgreSQL port, non-root API/worker, same-origin Caddy `/api` handling, locked
backend/frontend builds, secret-file wrappers, production guards, and private
volume initialization. The Caddy configuration has mutually exclusive `handle`
blocks so Caddy directive ordering cannot rewrite `/api` to the SPA. The package
uses Caddy 2.11.4 and PostgreSQL 16.15 images.

This host had no Caddy executable and no Docker Compose plugin. No container
image was built or pulled, no container was run, and no HTTPS or PostgreSQL 16
recovery result is claimed. No tooling was installed to change that limitation.

## Stage 6 frontend design refinement

The Stage 6 candidate adds official Carbon React 1.116.0, React-is 19.3.0,
local IBM Plex Sans/Mono assets, and Sass 1.104.1. The initial dependency add
was announced before imports and ran with bundled Node 24/pnpm 11, workspace
cache/temp paths, `IBM_TELEMETRY_DISABLED=true`, and `--ignore-scripts`. The
installed Carbon postinstall was inspected as `ibmtelemetry --config=telemetry.yml`
and did not run. The resolved `@carbon/icons-react` postinstall has the same
telemetry command and is explicitly denied. `frontend/pnpm-workspace.yaml` denies
the discovered Carbon/Plex telemetry build scripts while retaining `esbuild`; the native launcher
and `deploy/Dockerfile.web` export the same opt-out before frontend dependency
operations. Prior focused static native/package-policy tests passed 16/16; the
post-correction icon-policy check is recorded below.

The application has a System/Light/Dark Carbon root theme, local Plex faces with
the shipped IBM Plex OFL notice, shared Carbon controls/status surfaces, and a
responsive shell across auth, patient, research, and administrative routes.
Routes, form order, consent/retention text, session/API logic, chart geometry,
missing/zero behavior, time metadata, and denominators were preserved. The first
browser candidate omitted Carbon's layout Sass module and therefore left control
layout custom properties unset. The correction imports Carbon's supported layout
module rather than adding local size overrides. After rebuild, main's browser
recheck measured a 32px theme control, 40px email/password fields and password
visibility control, and a 48px submit control with expected padding.

The source checks at `38d7943` passed:

- `pnpm test`: 21 files, 72 tests.
- `pnpm typecheck` and `pnpm build` with telemetry disabled and workspace temp/cache.
- `pnpm install --lockfile-only --frozen-lockfile --ignore-scripts`: passed.
- `git diff --check`: passed.
- Focused post-correction Login/Invitation/Contribute regression: 11/11; the
  isolated specification auth/upload probe: 3/3; adapted independent
  session/invitation probes: 20/20; affected native telemetry/package-policy
  test: 1/1.

The independent specification review's first full run was 65/66 because the
Contribute source-receipt assertion held a stale node across a normal refresh; its
rerun was 66/66. The correction performs fresh source/upload placement queries
inside `waitFor`. The final 21-file/72-test run above is the post-correction
regression evidence; this record does not recast the review's first run as passing.

The same reviewer rechecked clean `38d7943` and retained that commit's 21-file
72/72 suite, 3/3 original specification probes, 20/20 adapted probes, production
build, frozen-lock, policy, typecheck, and diff evidence. It found one copy-only
invitation issue: the recognized unauthenticated existing-account 401 correctly
marked the password invalid, but its helper told the person to choose a new
password. The follow-up changes that helper to the neutral `Check the password.`
for both recognized password cases without changing the safe alert, error
classification, API, or session behavior. Its new reviewer guidance probe passes
1/1, focused Login/Invitation tests pass 7/7, and typecheck passes. A full suite,
build, frozen-lock, and adapted-probe rerun was intentionally not repeated for
this copy-only change at that point. The same reviewer then approved `cadb114`
after fresh focused checks; its earlier broad results remain attributed to
`38d7943`. The independent quality review below adds fresh broad evidence.

The unchanged 20 independent session/invitation probe sources were reproduced
through their original configurations. Fifteen passed. The five failures were
only former unqualified `role=alert` assumptions: Carbon TextInput permanently
adds an empty counter announcement, so one count assertion, two unique-alert
queries, and two absence assertions now see a non-application alert. The original
sources and JSON reports under `frontend/.local/stage6-original-probe-*.json`
remain untouched. Ignored Stage 6 compatibility copies use a narrow helper that
requires the actual message-bearing Fieldwork Carbon inline notification and
preserves all original session, cookie, retry, request-generation, and body-race
assertions. Those adapted cases pass 20/20. This does not claim that the
unchanged originals pass and did not change application auth/session behavior.

The pre-refactor asset baseline in `.local/stage6-asset-baseline.json` was
341,487 bytes JavaScript (99,878 gzip) and 23,651 bytes CSS (5,929 gzip). The
production build at `38d7943` emits 450,642 bytes JavaScript (133,652 gzip) and
301,063 bytes CSS (34,460 gzip), plus five local Plex files totaling 100,616
bytes (100,756 gzip). The increase is recorded as the cost of selected Carbon
component/theme/layout CSS and the design foundation; it is not a performance or
Lighthouse claim.

Main recorded the initial Stage 6 browser walkthrough and method at
`.local/stage6-browser-evidence.md`. It covered Sign in, incomplete invitation,
all four research pages, all four patient pages, Studies, People & access and
Operations across a light/dark walkthrough with representative route, theme and
viewport combinations. It was not an exhaustive route-by-theme matrix. The menu
Escape, navigation focus, skip link, theme/range persistence, chart labels and
date-error association were also observed. The initial fixes verified in-browser
included the sidebar Select/nav ordering, non-wrapping metric labels, and the
export selected-date label/value's 6px gap. Sampled solid-background visible text
contrast pairs included dark daily coverage 4.686:1, raw detail/white-teal
5.473:1, and light tertiary blue/gray 4.548:1.

The independent specification review identified the export-form overflow, and main
then reproduced it in the controlled browser at an actual 900px viewport (885px
document client width, 933px page width; the export options measured 511px client
width and 616px scroll width). Main's focused
post-correction browser recheck measured no page overflow at 900px (885px client
and page widths; 511px export-options client and scroll widths) or 1024px (1009px
client and page widths; 625px export-options client and scroll widths). The form
used its one-column usable-width composition in both cases. It also confirmed that
a login 401 marks both credentials invalid and describes them with the same unique
safe alert, while an incomplete invitation leaves password invalid/description
state unset; the dark 390px helper text and sampled rendered contrast passed. The
known invitation 401/422 and selected-filename checks remain isolated-test evidence,
not live browser picker or invitation claims. These measurements remain scoped
evidence, not a complete accessibility certification.

The available browser binding did not expose Lighthouse, actual 200% zoom, OS
color-scheme/reduced-motion emulation, or live Google/Takeout checks. None was
claimed or bypassed. The browser rehearsal used the documented native instance,
whose data includes a historical March 9 test upload; it is not evidence of a
fresh final seed. The rejected BROWSER-QA access mutations remained unexecuted.

### Final Stage 6 review gates

Both specification and independent quality reviews approve clean `cadb114`.
The fresh quality reviewer independently passed 72 tests across 21 frontend files,
20 narrowly adapted critical probes, four existing specification closure probes,
typecheck, production build, frozen-lock verification, the affected package-policy
test and diff checks. It independently compared all original/adapted probe files;
four change only application-alert selection, and two are identical. Original
unadapted results remain 15/20 and are not relabeled as passing.

At this exact commit the independent production measurements are 450,615 bytes
JavaScript (133,646 gzip), 301,063 bytes CSS (34,460 gzip), and five local font files
totaling 100,616 bytes. The reviewer inspected 21 explicit telemetry package deny
entries covering all 50 retained installed versions. No collector ran. Its final
frozen-lock check passed using the existing policy-verification cache copied into
a workspace review cache, with all policies enabled. Two earlier bounded uncached
DNS attempts are preserved; this is not a new online registry audit.

The reviewer inspected main's browser report, measurements and nine native
screenshots without operating live services or browser controls. Reports and
command logs reside under `.local/stage6-spec-approved-cadb114` and
`.local/stage6-quality-review-cadb114` in the isolated build worktree. Later fresh
main-checkout evidence will have its own root `.local` paths.

## Integrated correction evidence after `d8eebed`

This records the bounded local correction of the two final integrated-review
findings. It is not final root integration, runtime acceptance, or an approval
claim.

### Native runtime environment boundary

The preserved review source and red output remain unchanged at
`.local/final-integrated-review-d8eebed/probe-native-environment.py` and its
adjacent JSON/JSONL files. A copied run in
`.local/integration-corrections-d8eebed-probe-native-environment.py` reproduced
the reported pre-correction condition: bootstrap and start capture children did
not receive temporary or XDG cache/data/state settings, and Python selected the
system temporary candidates first.

`scripts/fieldwork` now creates and validates private temporary, XDG
cache/data/state, pnpm home/store/cache/state, and uv cache paths before every
mutating command's dependency or service child is reached. It exports `TMPDIR`,
`TEMP`, `TMP`, the applicable XDG write locations, pnpm configuration aliases,
and uv locations at that boundary. The telemetry opt-out remains before those
children. `initialize_status_paths` does not call this export helper, so `status`
remains read-only. `XDG_CONFIG_HOME` is deliberately left inherited: it is a
configuration/policy discovery path, rather than an owned write location.

The new capture-only regression
`backend/tests/test_native_environment.py` sources the actual launcher into a
relocated checkout with spaces, replaces installers, database work, readiness,
and service programs with disposable capture children, and invokes `bootstrap`,
`start`, and `test`. It supplies hostile inherited temporary, XDG write, pnpm,
and uv variables. It observed 4 bootstrap, 3 start, and 8 test/dependency child
boundaries. Every child received the private write paths and telemetry opt-out;
Python's first temporary candidate was the private `TMPDIR`; the private
directories were non-symlinked mode `0700`; and the inherited external root was
never created. The same assertion confirms that inherited `XDG_CONFIG_HOME`
remains available.

`PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -m pytest
backend/tests/test_native_environment.py backend/tests/test_native_command_surface.py -q`
passed **16/16** in 9.35 seconds. This command required the local macOS sandbox
exception only to inspect the suite's disposable `time.sleep` lock child; it did
not start Fieldwork services or touch application data. `bash -n
scripts/fieldwork`, `ruff format --check .` (68 files), and `ruff check .` also
passed. A real pnpm configuration read with inherited configuration discovery
and explicit owned cache/state/store settings resolved `cache-dir`, `state-dir`,
and `store-dir` respectively to
`.local/integration-corrections-d8eebed/pnpm-config-check/{cache,state,store}`.
It performed no installation.

### Invitation-password client boundary

`ApiClient` now attaches the fixed internal code
`invitation_password_invalid` only to `/invitations/accept` HTTP 422 responses
with either the exact controlled domain detail from
`backend/app/api/invitations.py` or a Pydantic validation issue whose `type` is
`string_too_short` or `string_too_long` and whose location is exactly
`["body", "password"]`. The payload itself is not carried to the page or shown
to the user. `InvitationPage` uses that code for an unauthenticated new-account
password association, retains the established invitation-specific 401 behavior,
and keeps token, network, signed-in, and account-state failures at form level.

`frontend/src/api/client.test.ts` covers the exact domain response, the schema
maximum-length response, and a token-shaped negative control. The new
`frontend/src/pages/auth/InvitationPage.http.test.tsx` exercises the actual
`ApiClient → createFieldworkApi → InvitationPage` chain for missing and short
new-account passwords, the existing-account 401, token 422, inactive-account
403, signed-in 422, and a transport rejection. It confirms generic safe text,
password field association only where appropriate, request body/credentials, and
the unchanged invitation 401/session behavior.

The original review probe is unchanged at
`frontend/.local/final-integrated-review-d8eebed/invitation-http.probe.tsx`.
Its copied actual-client run plus a classified version of the old direct
auth/upload fixture pass **7/7** in
`frontend/.local/integration-corrections-d8eebed/`. The untouched original
`frontend/.local/stage6-spec-review/auth-upload.probe.tsx` remains **2 passed,
1 failed** because its remaining test constructs an unclassified direct
`new ApiError(422, safeMessage)` state that the real client cannot produce. No
message-matching compatibility branch was added to make that obsolete fixture
pass. The unaffected original invitation guidance probe passed **1/1**.

### Current bounded gate

With Node 24/pnpm 11 and all temporary/cache/state writes directed to
`.local/integration-corrections-d8eebed/frontend-full` while preserving config
discovery, the shipping frontend gate passed: `pnpm test` **22 files, 81 tests**;
`pnpm typecheck`; and `pnpm build` (972 modules, 451.13 kB JavaScript and
301.06 kB CSS before gzip). The unchanged accepted Stage 6 compatibility copies
in `frontend/.local/stage6-probe-adapters` passed **20/20**. Carbon emitted its
existing feature-flag notice during frontend tests; it was not a test failure.

### Shutdown identity disappearance race

A coordinator-owned root switchover at `221196c` exposed a narrow macOS race:
an owned API completed its normal shutdown after SIGTERM, then exited between
the runtime helper's `ps` identity reads and its `lsof` cwd lookup. The initial
stop therefore returned the safe inspection error instead of recognizing the
already-dead process. The source record is main's root-local
`.local/final-switchover-initial.json`; this correction did not operate those
services.

`scripts/runtime.py` now performs one new liveness check only after a failed or
empty cwd lookup. A confirmed `ProcessLookupError` becomes `MissingProcess`, so
the existing stop wait removes the stale metadata. A PID that remains present,
including a potentially reused PID, still raises the same safe inspection error
and receives no signal. This does not change the existing pre-signal identity
checks or allow stop-by-PID behavior.

Two mocked OS-boundary tests in `backend/tests/test_runtime_manager.py` first
reproduced the failure: successful liveness and `ps` reads, failed `lsof`, then
process disappearance caused the old code to raise `RuntimeErrorSafe`. The
corrected test confirms metadata removal after that specific exit. Its companion
confirms a still-present/uninspectable PID remains fail-closed and observes only
the two liveness probes, never SIGTERM. The focused isolated command
`PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -m pytest
backend/tests/test_runtime_manager.py backend/tests/test_native_command_surface.py
backend/tests/test_native_environment.py -q` passed **27/27** in 12.37 seconds
under the required process-inspection sandbox exception. It used disposable
sleep children, capture stubs, and a loopback test socket only.

### Fresh-root package-build policy correction

The coordinator's first fresh-root bootstrap at `a606636` prepared the locked
backend and frontend dependencies and passed the 292-entry supply-policy check,
but pnpm then stopped with `ERR_PNPM_IGNORED_BUILDS` for
`@parcel/watcher@2.6.0`. The preserved cold-attempt log and result are
`.local/final-bootstrap.log` and `.local/final-bootstrap.json`. This is a
cold-install policy gap; the earlier warm-cache checks are not treated as a
cold-install success.

The package is Sass `1.104.1`'s optional watcher dependency. Its only install
script is `node scripts/build-from-source.js`, which invokes `node-gyp` only
when `npm_config_build_from_source=true`. The lock includes the matching
optional `@parcel/watcher-darwin-arm64@2.6.0` package, whose `watcher.node` is a
Darwin arm64 Mach-O binding. The workspace now explicitly classifies
`@parcel/watcher` as `allowBuilds: false`; all 21 telemetry denies remain false
and `esbuild` remains the only true entry.

`backend/tests/test_lab_package.py` first failed on the absent classification
and then passed **1/1**. Pnpm 11's read-only `config get allowBuilds --json`
reported the new false entry alongside the retained policy. Node 24 loaded the
locked watcher and all four exported watcher functions from the prebuilt
binding. `pnpm typecheck` and `pnpm build` then passed with workspace-owned
temporary/cache/state paths. No install or build script ran in this worktree;
the coordinator's documented fresh-root retry remains separate.

No application service, database, seed, private data, browser, invitation, or
access mutation ran for this correction. No dependency installation ran. A fresh
root integration, native launcher acceptance, full backend/application gate, and
the already-planned final review remain separate work.

## Final integrated review and root delivery

Independent Astra xhigh review first requested corrections at `d8eebed`.
`221196c` closes both material findings: the native launcher exports validated
checkout-owned temporary/cache/state paths before dependencies and child services,
while preserving user config discovery; invitation password errors use an exact
safe client code through the real HTTP-client-to-page boundary. A separate
specification recheck and the integrated reviewer approved the affected change.
The unchanged direct-component probe remains 2/3 because its error fixture lacks
the actual client classification. An independently checked compatibility copy
changes only that code fixture and passes 3/3; the unchanged real HTTP probe passes
4/4. Earlier Carbon alert-selector compatibility copies and their original failures
remain separately recorded above.

During actual switchover, an owned API exited between identity and cwd reads.
`a606636` classifies only a confirmed disappearance as an already-ended process,
retaining fail-closed behavior for a live or uninspectable PID. Independent review
passed 32 boundary probes and the two shipping regressions. Worktree shutdown then
completed normally; no database or private files were removed. The cold-install
policy correction at `481aa190` explicitly denies the optional watcher install
hook. The final integrated reviewer approves exact code
`481aa190ebd49628b5e1307fb3d5954001e69344`; prior approvals carry forward for
unchanged scope. No material code-review findings remain open.

The root checkout was safely fast-forwarded to that code. Pnpm's failed first
attempt had added exactly one unresolved watcher policy placeholder. Its diff was
preserved as `.local/final-bootstrap-pnpm-generated-policy.patch`; only that
confirmed generated line was removed before the reviewed policy commit was
integrated. The original untracked pnpm store and all historical evidence remain.

### Actual main-checkout acceptance

All new result paths in this subsection are relative to the **main project root**.
Historical reviewer/rehearsal paths elsewhere in this document are relative to
`.worktrees/fresh-build`, unless explicitly stated otherwise.

- Bootstrap retry at `481aa190` succeeded in **52.624 seconds**, ending
  2026-09-20 05:37:11 UTC. It reused dependencies and policy verification from the
  preserved failed cold attempt, created a new native PostgreSQL 14 cluster and
  application database, migrated through `20260919_0008`, seeded and started.
  `.local/final-bootstrap-attempt-2.json` and `.log` preserve the complete run;
  `.local/final-bootstrap.json` and `.log` remain the initial 212.231-second failure.
- `.local/final-ownership-before-tests.json` independently matches recorded and
  actual PID/start/command/cwd for root PostgreSQL, API, worker and web. No service
  command points into the old worktree; database port 56441/data directory agree.
- The complete root `scripts/fieldwork test` exited 0 in **98.601 seconds**, ending
  05:39:20 UTC: **169 backend tests** in 82.71s; Ruff format across 68 files and lint;
  **81 frontend tests across 22 files**; TypeScript and production build. Tests use
  a separate database and private test storage. Evidence is
  `.local/final-native-gate.json` and `.log`. This was the one complete gate after
  relocating to the root; subsequent documentation-only changes do not alter code.
- Read-only SQL at 05:39:39 UTC confirms 100 primary/101 total participants,
  327,243 daily rows from 2023-03-09 through 2026-03-08, 6,510 raw step/heart-rate
  records, 35 sleep sessions and 140 stages. There are no nonseed raw contributions,
  source connections, export jobs, invitations or browser-QA accounts. Evidence:
  `.local/final-acceptance-seed.json`.
- Four-role HTTP acceptance at 05:39:42 UTC confirms readiness 200/no-store health
  responses, 100 authorized coded researcher rows, 1,091 recorded steps days over
  the full range, researcher and patient March 8 daily/detail asleep 360, mock-only
  availability, and 403 for admin/secondary-researcher access to primary health.
  Each of the four public demo sessions logs out and then receives 401 from `/me`.
  Evidence: `.local/final-acceptance-http.json`. Login/logout were its only writes.
- Main's controlled browser pass covers researcher overview/detail/empty exports,
  patient own charts/seed-only contribution history, and administrator clean study,
  people and empty invitation views. It verifies displayed sleep 360, UTC/original
  offsets, normal role transitions and explicit synthetic/live-unavailable labels.
  Three unedited native PNGs were saved and visually inspected in
  `.local/final-browser`; its `acceptance.md` and DOM snapshots describe the exact
  scope. Final native viewport 1280×720 has page client/scroll widths 1265/1265;
  System theme is restored and the fresh browser error log is empty. Earlier Stage6
  evidence supplies the broader responsive/theme checks; this is not a second full
  matrix or an automated end-to-end suite.

The integrated reviewer separately audited the final root logs, helpers, timestamps,
counts and artifact hashes without rerunning tests or changing services/data. Its
report is `.worktrees/fresh-build/.local/final-integrated-review-481aa19/final-root-evidence-review.md`.
It supports the bootstrap, ownership, native gate, SQL and four-account HTTP claims;
main owns the separate browser and cleanup evidence. Older manual API/worker/web
and the exact original PostgreSQL cluster were stopped after identity checks;
`.local/final-cleanup.json` records the outcome. All historical benchmark/private
files and both verified recovery snapshots remain intact.

### Remaining unexecuted validation

The Google implementation gap was addressed in the October application work below;
live in-app authorization remains unverified and real Takeout archives are unsupported. No
container build/run, public HTTPS, PostgreSQL 16 container recovery, institutional
consent integration, full native-resolution three-year benchmark, Lighthouse or
clinical/regulatory certification result is claimed. Neither rejected BROWSER-QA
access mutation nor expanded withdrawal browser QA was executed. Isolated automated
boundary tests and native PostgreSQL 14 recovery evidence remain clearly separate.


## October 4, 2026 — Google application integration

Implemented directly in the root checkout without subagents, as requested.
The full backend suite passed **359 tests** in isolated PostgreSQL schemas; the
frontend suite passed **84 tests**. Ruff, TypeScript and the production build passed.
After the final scheduler/UI changes, the 25 Google application tests and seven
contribution/Google UI tests passed again, followed by a fresh production build.
Logs are local-only under `.local/google-application-tests.log`,
`.local/google-frontend-tests.log`, `.local/google-frontend-focused.log` and
`.local/google-frontend-build.log`.

New tests cover session-bound single-use OAuth/PKCE, actual partial-scope token
exchange through Google's libraries with controlled HTTP responses, encrypted
refresh storage/rotation, safe transient failures, consent version renewal,
withdrawal before callback exchange, disconnect during authorization, identity
uniqueness, consent-aware scheduling, failed-fetch atomicity, empty snapshot
replacement, sleep deletion, preservation of ungranted metrics/other sources,
and bounded per-day heart-rate reconciliation as history grows. Configuration
installer tests verify private file modes, secret-free output and preservation
of the encryption key on repeat invocation.

The desktop browser inspected the real Carbon components using visibly marked
local fixtures: Google scope/progress controls, patient consent acknowledgement
and the administrator study-document editor. No real Google authorization or
privileged account change occurred during this UI pass. A new mobile/theme
matrix was not executed. Earlier browser validation remains historical evidence.

Schema `20261004_0009` is applied by every isolated DB fixture. The new Compose
Google overlay has code/static review only, not a container deployment rehearsal.
The current native demo database was not migrated or reseeded; its services were
not restarted. Private app configuration was generated and validated locally,
without printing values; its real callback still requires Cloud registration.

A prior memory-only diagnostic mapped twelve populated real Google samples.
That evidence does not validate this application's refresh lifecycle or a
persisted live import. The next live check requires the registered application
callback, a non-demo installation, the lab's actual consent document and the
participant authorizing the Google/Fitbit account with the recorded data.
