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
research and patient charts. Fresh final-root browser screenshots and final-root
browser acceptance remain separate pending work; padded/intermediate captures are
not final presentation evidence.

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

The complete focused Stage 5 operations suite passed 17 tests in 3.45 seconds.
It covers readiness, password input and redaction, runtime identity and
symlink-safe metadata/log/launcher roots, the disposable occupied-port guard,
backup inventory/digest checks, configurable Vite proxy behavior, recovery
rehearsal refusal paths, and the isolated PostgreSQL boundary test. That
boundary test exercised sample upload and worker,
  researcher query and ZIP manifest, mock disconnect denial, withdrawal/revoked
  export denial, and invitation/account acceptance. Its withdrawal runs only in
  a disposable pytest schema and does not alter the primary demonstration.

## Full native gate

The native `scripts/fieldwork test` command completed successfully on the
dedicated Stage 5 PostgreSQL 14 test database and private test storage. It ran
149 backend tests in 89.58 seconds, Ruff format across 67 files, Ruff lint,
18 frontend test files with 57 tests, TypeScript typecheck, and a Vite production
build. The command uses the locked dependencies and private uv/pnpm caches; its
private log is `.local/stage5-native/full-gate-green.log`.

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

## Pending evidence

- From a committed application revision, run the dedicated PostgreSQL 14 backup
  and fresh-target restore rehearsal, then validate an authorized restored query
  and a representative export manifest/revision comparison.
- Complete independent Stage 5 specification and quality reviews, then integrate
  and verify the final root runtime.
- Capture freshly inspected final-root browser screenshots. Do not substitute
  historical or padded captures for that evidence.
