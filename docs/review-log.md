# Implementation review record

This records review checkpoints, not production readiness. The final validation
report will separately identify executed application, browser, and recovery checks.
Implementation uses Terra max; independent specification and quality reviews use
Astra xhigh, as requested.

## Stage 1: accounts, authorization, and participation

Implementation commits: `a6f089a`, `e5efa7d`, `60c48db`.

Specification and independent quality reviews approved the corrected stage.
The final quality reviewer independently ran 27 PostgreSQL tests, Ruff, and
format verification. Concurrent consent, sharing, and withdrawal mutations were
corrected to lock and refresh the enrollment through transaction commit. Both
transaction orderings were exercised; withdrawal prevents later sharing or
consent reactivation through these routes.

## Stage 2: ingestion and provider boundary

Initial implementation: `5214b23`. Documentation clarification: `688ef11`.

The implementer and specification reviewer independently obtained 75 passing
backend tests with clean Ruff and formatting. The reviewer additionally ran four
isolated reproductions that failed, demonstrating gaps beyond the existing suite:

- An expired final-attempt lease could be selected indefinitely before the failed
  transition was flushed.
- Moving a canonical step observation could remove an unchanged equivalent
  observation from another source.
- Moving a canonical sleep session could expose a formerly suppressed session on
  another local date without rebuilding that date's daily summary.
- A streamed oversized upload returned a generic parsing error instead of the
  controlled size-limit response.

A further worker-level reproduction confirmed that an upload declaring the
mock provider's source label and logical key could replace that provider's
observation. Replacement identities need distinct server-assigned namespaces
for uploads and connected sources. The main agent also reproduced changing ZIP
timestamps in otherwise identical generated samples; fixed archive metadata is
required for byte-level determinism.

The main agent and reviewer also checked controlled Google fixtures against the
official v4 reference. Corrections are needed for nested heart-rate offsets,
Z-normalized timestamps with independent observed offsets, classic stage labels,
nested sleep revision timestamps, and the actual processing-status enum values.
Live credentials are not necessary to test these mapping rules.

Corrections were committed in `10b4af5` and `7187f48`. Follow-up specification
review also caught window-edge duplicate publication and lost conflict metadata
when an existing observation won an equal-revision disagreement. The corrected
implementation separates write dates from surrounding read context, retains
lossless source snapshots, and records conflict lineage across steps, heart
rate, and immutable sleep successors.

Specification review approved `7187f48` after independently running 84 backend
tests and eight reviewer reproductions, with migrations through `0005`, Ruff,
formatting, and diff checks passing.

The fresh quality review reproduced three further defects: permanently stopped
scheduling after sharing resumed, incomplete source-reference merging when a
third conflicting source won, and corrupt ZIP members being retried as internal
failures. Corrections in `004017e` preserve bounded authorization rechecks and
disconnect races, merge all source references, and classify malformed archives
as controlled terminal failures. A final correction in `a852ba0` restricts the
synthetic format to stored/deflated members and handles JSON nesting overflow.

Quality review approved `a852ba0` after independently running 97 backend tests
and six reviewer/parent regressions. Stage 2 specification and quality gates are
complete. Later stages must preserve these publication and query boundaries.

## Stage 3: research, reproducible exports, and the full demonstration

Initial implementation `1efeccb` passed 120 backend tests. Independent specification
review identified synthetic uploads being labeled non-synthetic, omitted raw source
digests in export inventories, missing comparison interpretation metadata, and
formatting failures in the new migrations.

Correction `fa70da3` passed 125 tests and whole-backend lint/format checks. It records
verified synthetic classification independently of acquisition method, freezes
identity-safe raw source lineage with export inputs, and adds comparison/sleep
metadata. The reviewer independently confirmed the original defects were fixed,
then reproduced a new comparison race: a concurrent import could change current
pointers between the value calculation and metadata lookup, causing an error or
attaching new provenance to old values.

Correction `b4b8b4` captures exact immutable summary revision IDs in the same
statement as the aggregate values, then resolves metadata from those revisions in
bounded batches. Moved-date and same-date concurrent publication regressions pass.
The implementer ran 127 backend tests; specification review approved after fresh
query/API tests and both independent reproductions, plus full lint/format/lock
checks.

The fresh quality reviewer independently ran all 127 tests and clean lint,
formatting, and lock checks, then reproduced two additional defects. A complete
sleep-stage sequence without an optional source summary produced a known daily
duration but null duration in session queries and exports. Cross-queue selection
also used creation time while claiming used due time, breaking the intended
ordering when retries were present. Correction `cb9061b` makes all sleep paths use the canonical duration calculation
and explicitly prioritizes eligible jobs by `(created_at, id)` in both queues;
due time and lease expiry control eligibility. The full backend suite passed 130
tests in 57.55 seconds. Quality review approved after independently running 65
relevant integration tests and all three original reviewer regressions, with
whole-backend lint/format/lock/diff checks clean. Both Stage 3 review gates are
complete.

Parent verification separately exercised the running HTTP API, authorized scoped
reads and download, no-store responses, and logout denial. After the source-lineage
correction, the parent measured full 100-person/three-year daily and selected raw
exports and independently verified ZIP/CSV digests, row counts, safe output fields,
and all five contributing raw source digests/classifications. A maximum comparison
returned 300 summaries over 327,243 daily records in about six seconds. Measured
conditions and limitations belong to the benchmark report; no full native-history,
container, live Google, or lab-server validation is implied.

## Stage 4: the complete web experience

The React application provides patient, researcher and administration workspaces
against the real API, including invitations, contributions, mock source controls,
scoped data exploration, coverage, comparison, export receipts and downloads.
Initial frontend implementation was `fe5f83d`. Backend corrections `fa8c305` and
`d325d7c` normalize sleep-duration arithmetic to UTC, keep original offsets, move
the standard sample/mock fixture to March 9 outside the seed's raw window, and
identify new exports with the corrected calculation version.

Specification review required coherent date/cohort state across navigation,
scope-wide clearing on permission loss, clear loading/error/absence states,
elapsed-time chart geometry and truthful availability labels. The independent
quality review additionally required request-generation checks through response
body consumption, guarded export saves, visible logout retry, invitation
continuation for new and existing accounts, and serialization of requests that
can replace the session cookie. Tests cover sign-out during delayed invitation
and session-refresh responses, as well as current versus obsolete 401 responses.

The final frontend gates approve `8e1ff9d`. The shipping frontend suite has
`56` passing tests, with TypeScript, production build, frozen lockfile and diff
checks passing. Independent reviewer reproductions cover the corrected behaviors;
both reviewers independently ran all 20 preserved probes at the approved head. Backend verification remains 132
tests plus an independent fresh-seed check showing March 8 daily and detail sleep
both 360 minutes. No backend change occurred during the later UI/session corrections.

Main browser verification exercised normal authentication and invalid credentials,
patient sample/duplicate/malformed uploads, real worker receipts, mock sync and
disconnect, study-scoped displays, coverage keyboard controls, persistent dates
and cohorts, unknown/zero/missing distinctions, and actual export controls. ZIP
contents from the UI-requested exports were independently verified through an
authorized API download. Responsive checks include phone and intermediate desktop
widths, with readable chart columns and contained tables/forms. The final validation
report distinguishes these walkthroughs from automated tests and records the two
optional access changes rejected by automatic approval review.

Stage 5 operations/recovery and final-root runtime verification remain separate
gates; Stage 4 approval alone is not a complete handoff or production-readiness claim.

## Stage 5: native operations and recovery

Both specification and independent quality reviews approve `f787575`.
The native launcher manages only identified checkout-owned processes; readiness
checks the database migration head. The lab package and secret/admin command
surface have static validation, with container/HTTPS execution still unperformed.

Reviews caught a PostgreSQL log-leaf symlink risk, concurrent duplicate process
admission, backup/start overlap, and an inherited-descriptor collision in the
operation handshake. Corrections reject unsafe log targets, serialize lifecycle
and snapshot operations, prevent lock inheritance by services, and preserve an
existing FD9 through all handshake outcomes. The final specification reviewer
independently passed24 runtime/native tests,15 descriptor layouts andsix restoration
cases. The independent quality reviewer passed24 tests,seven token-reading layouts,
six restoration cases, lock noninheritance/reacquisition and both original races.

The full native gate at `6ce2da4` passed164 backend and57 frontend tests, lint,
formatting, typecheck and production build. Two real PostgreSQL14 backup/restores
are recorded in Validation. The second, also at `6ce2da4`, verified95 private-file
hashes,91 references in each database, schema revision, authorized query, complete
export manifest and the1990-byte ZIP digest. The final `f787575` change is confined
to pre-spawn descriptor preparation; its focused tests do not imply another full
application gate or recovery run. All original snapshots/private data are preserved.

The user-requested Stage6 frontend refinement, fresh integrated review and final
main-checkout runtime remain separate gates before delivery.


## Stage 6: requested frontend design refinement

Specification and fresh independent quality reviews approve `cadb114`.
The user-invoked design skill explicitly treats dashboards separately; this stage
uses its suggested Carbon foundation with local Plex fonts, semantic light/dark
and System themes, consistent controls, responsive navigation and accessible error
associations. Fieldwork identity, routes, form order, consent, data and session
semantics remain preserved.

Specification review closed five findings: export options overflowing at tablet
widths, credential error associations, hidden selected archive filenames, an
omitted Carbon icons telemetry deny entry, and a stale-node receipt test. A final
helper-copy correction gives accurate guidance for both new and existing invited
accounts. Main reproduced and rechecked the export defect at actual 900/1024px
viewports and the login error associations in the controlled browser.

The independent quality reviewer inspected the final composition, installed Carbon
handlers, package policy, original/adapted probes and nine saved browser screenshots.
Fresh checks at `cadb114` passed 72 frontend tests, 20 adapted critical session
probes, four specification closure probes, typecheck, build, frozen-lock policy
verification, one affected package-policy test and diff checks. The original probes
remain preserved as 15/20: their five failures assume one or no global alert, while
Carbon includes empty counter alerts. Independently compared compatibility copies
change only application-alert selection; all substantive assertions remain.

The final asset measurements are 450,615 bytes JavaScript (133,646 gzip), 301,063
bytes CSS (34,460 gzip), and five local font files totaling 100,616 bytes. No
Lighthouse or complete accessibility certification is implied. Frozen-lock
verification reused the existing policy cache after two bounded DNS failures;
no supply-chain policy was bypassed and no telemetry collector ran.

Reports are preserved under the build worktree's ignored .local directories:
stage6-spec-approved-cadb114 and stage6-quality-review-cadb114. Final integrated
review and fresh main-checkout acceptance remain separate delivery gates.


## Final integrated review and main-checkout delivery

Independent Astra xhigh review at `d8eebed` found two integration gaps: native
child/dependency environment isolation and invitation password error classification
through the actual HTTP client. Terra max corrected both at `221196c`; the affected
specification review and integrated review approved that head. Subsequent observed
shutdown and cold-install defects received narrow Terra corrections and independent
Astra rechecks at `a606636` and `481aa190`, respectively. Final code approval is
`481aa190ebd49628b5e1307fb3d5954001e69344`, with no material finding left open.
The exact reports remain in the worktree's `.local/final-integrated-review-*` and
`.local/stage6-spec-client-review-221196c` directories.

Main integrated the approved code into the project root. The first cold bootstrap
failed on an unclassified optional watcher hook; its original log and generated
placeholder diff remain preserved. After explicit deny classification, the retry
succeeded in 52.624 seconds using the already-installed dependencies. The complete
root native gate then passed 169 backend and 81 frontend tests, lint, typecheck and
build in 98.601 seconds. Fresh read-only seed and four-role HTTP checks passed.
A separate reviewer evidence audit confirms the root head, logs, helper semantics,
chronology and counts; it does not claim to have operated the browser or services.

Main's final browser acceptance verifies the clean researcher, patient and admin
workspaces and saved three native screenshots. The old owned manual services and
original PostgreSQL cluster were stopped with identity checks; files were retained.
The verified root application remains running at 127.0.0.1:5180. Handoff and
Validation record commands, evidence locations and mock/live/Takeout/container
limitations. No remote push, publication or deployment occurred.
