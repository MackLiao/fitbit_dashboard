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
