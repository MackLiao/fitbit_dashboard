# Stage 3 implementation brief

Execute after Stage 2 specification and quality approval. This expands the
approved Stage 3 scope; it does not claim that these features exist.

## Deliverable

Implement researcher and patient data queries, durable researcher CSV exports,
a reproducible synthetic demonstration, and executable workload measurements.
Use a fresh Terra max implementer, then separate Astra xhigh specification and
quality reviews. Keep work local; no publication or live integration.

Read the current models, migrations, authorization helpers, worker, publication
selectors, and `docs/data-contract.md` before changing code. Discover the current
Alembic head rather than assuming the next revision number. Suggested modules
are `research`, `exports`, and `demo`, split where responsibilities warrant it.
Add real PostgreSQL integration tests and an executable `scripts/benchmark.py`.

## Query behavior and permissions

- Researchers can list their active studies, then the coded participants whose
  active, eligible enrollment has sharing enabled and latest consent granted.
  Do not return participant names, emails, source account identifiers, device
  names, raw archive labels, source logical keys, or storage paths.
- Research routes require the explicit study relationship; access through a
  different study or a patient's ownership must not substitute for that scope.
  Admin membership alone grants no measurement access.
- Provide participant directories, available date ranges, coverage by metric
  and date, daily trends, available raw-detail dates, bounded intraday steps and
  heart rate, canonical sleep sessions/stages, and descriptive comparisons.
  Patients use the same query services constrained to their own records,
  including retained records after study withdrawal.
- Every query and file access checks current authorization. Cover inactive
  studies, revoked memberships, sharing pauses, withdrawal, cross-patient
  requests, and independent admin denial. Avoid cached health responses; use
  appropriate `Cache-Control: no-store` headers.
- Use inclusive start/end local calendar dates in public APIs. Steps belong to
  their start-local date, HR to sample-local date, and sleep to end-local date.
  Return UTC instants plus original offsets for detail. Calendar strings must
  remain distinct from instants in the API contract.
- Bound date ranges, participant selections, returned points, and storage
  reads. Support a full three-year daily view for one participant, using
  explicit server aggregation if necessary. Avoid per-person/per-day database
  loops for cohort coverage. Do not read source snapshots for ordinary charts;
  charts use the authorized canonical data indexes.
  Dense intraday plots use explicit deterministic aggregation within their
  point limit and report the original observation count; detail exports retain
  original stored rows. Cohort coverage is available in bulk to the UI.
- Return units, aggregation, provenance/synthetic status, time basis, available
  observations, and missing-data conventions. Missing remains null/absent;
  recorded zero remains a value. Do not interpolate gaps.
- Coverage describes available records, not device wear or adherence. Distinguish
  independent synthetic daily summaries from stored detail. A pending sleep
  record with unknown duration is different from no sleep record.
- Mean observed HR is not resting HR. Comparisons must state their weighting;
  an average of available daily means is acceptable when explicitly labeled.
  Sleep duration is decimal minutes asleep, with session count separate. No
  diagnostic scores, significance claims, or clinical interpretations.

Use `select_current_dataset` for a matching partition/summary snapshot and
`select_current_sleep_sessions` for canonical sleep and its contributing
immutable revisions. Preserve the corrected cross-source reconciliation rules.
Read multiple related current pointers consistently when a response promises
one snapshot. Expose a coherent typed OpenAPI contract for the next UI stage.

## Durable exports

Implement create, list, status, and authorized download for researcher exports.
Generation runs in the existing separate worker with durable attempts, leases,
ownership checks, retry policy, and safe failures. Cohort exports have no single
patient owner: integrate this coherently with the existing participant-scoped
ingestion jobs, without assigning a fake participant to an export. Generalizing
job metadata or adding a dedicated durable export queue is an implementation
choice; preserve ingestion and admin operations.

Check the requester and every selected study/participant scope at request,
generation, and download. Recheck before publishing a generated artifact. If a
selected participant becomes unauthorized, fail the request rather than silently
shrinking its cohort. Completed files stay private, and knowing a job ID never
authorizes download.

At generation, select exact immutable canonical partitions, daily-summary
revisions, and canonical/contributing sleep revisions under a consistent
database snapshot. Generate from those inputs, not later current pointers.
Permission rechecks must use fresh state even if input selection used a stable
snapshot. Later imports cannot change an existing export.
Artifact paths are unique to the generating attempt/revision: an expired worker
cannot overwrite a newer successful attempt through a shared job-ID filename.

Stream bounded CSV files into a private ZIP, with predictable filenames and a
manifest recording:

- Schema and calculation versions, export ID, generation time, study code,
  participant codes, requested dates, metrics, and resolution.
- Units, aggregation and weighting, time conventions, original-offset rules,
  missing-value conventions, source provenance, and synthetic flags.
- Exact input revision references and source digests where applicable.
- Output row counts, file digests, and warnings about missing raw detail or
  synthetic daily-only history.

For a large daily export, stream exact revision references into an inventory CSV
inside the ZIP. Reference that inventory's filename, digest, and row count from
the manifest; do not construct hundreds of thousands of revision objects in one
in-memory JSON list. Each output row must remain traceable to its immutable
input. Include separate sleep-session and stage files for detail exports.

Keep raw provider identities, source labels/keys, user emails, and filesystem
paths out of CSVs and manifests. Internal opaque revision IDs, digests, and
provider types can establish lineage. Neutralize formula-leading textual CSV
fields and use standard quoting. The ZIP's own digest belongs in artifact
metadata, not an impossible self-referential manifest digest.

Daily exports may contain clearly labeled synthetic summary history. Detail
exports contain only stored observations; never fabricate raw rows to fill that
history. Read original stored observations for detail exports rather than
reusing downsampled plotting responses; enforce export limits independently.
Select sleep by end-local date while retaining stage intervals that
begin on an earlier date. Empty or limited selections must produce meaningful
warnings or actionable failures, not invented all-zero files or downloadable
partial archives.

Test authorization at all three phases, scope changes, worker claims, CSV
escaping, archive/manifest digests, immutable revision selection after a later
import, canonical sleep lineage, and failed-generation privacy.

## Synthetic demonstration

On a fresh setup, seed exactly 100 participants in the primary `DEMO` study,
including `P-DEMO-001` / `patient@example.test`. Preserve the existing documented
admin and researcher accounts and synthetic password. Any second-study denial
fixture is additional and reported separately.

Use a fixed or persisted calendar anchor and documented deterministic seed.
Provide three calendar years of daily steps, mean observed HR, and minutes
asleep, with intentional missing days and recorded zeros. Account for leap days.
Do not generate daily-only rows one ORM query/flush at a time: approximately
329,000 summary revisions and their pointers require bounded bulk batches.

Seed selected recent raw windows for the documented patient and a useful small
cohort, including steps, HR, sleep sessions, and stages, through the shared
publication path. Keep those windows within documented ingestion limits.
Daily-only rows use `demo_summary` provenance, no raw partition, and null raw
observation counts. Actual seeded raw detail replaces matching current daily
summaries atomically and exposes its real counts.

The seed is explicitly nonproduction, idempotent, and preserves existing
account, enrollment, consent, sharing, withdrawal, and imported-current-data
choices. Rerunning it must not reactivate participation or overwrite imported
current data. Preserve deliberately removed current pointers as well as current
values; a source revision moving off a seeded date must not cause setup to
resurrect the old demo summary. Keep operator seeding separate from ordinary
application startup.
Tests should cover these invariants without repeatedly generating the entire
large dataset for every test case; also verify one full-scale fresh seed.

## Measurement and handoff

Measure the actual full seed, recent cohort coverage, a full three-year daily
query, a bounded intraday query, and representative daily/detail exports. Report
runtime/database versions, selected participant count, date ranges, actual
summary/raw/session/stage counts, output sizes, timings, and cold versus warm
conditions. Make the benchmark reproducible and its input counts checkable.
Describe a first run in a new process accurately; it does not establish an
uncached disk or database baseline. Do not flush host-wide caches for this test.

This workload does not establish capacity for continuous second-resolution HR
across 100 participants for three years. Preserve that distinction in reports.
Do not claim live Google access, real Takeout support, container execution, or
remote deployment.

Run the complete backend suite, lint/format, lockfile and migration checks,
self-review, and commit. Report the exact SHA, executed results, API contracts,
worker/export integration, seed command and anchor, benchmark evidence, and any
remaining limitation. The next stage implements the web interface against these
actual APIs.
