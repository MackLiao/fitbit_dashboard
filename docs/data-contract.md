# Fieldwork synthetic data contract

Fieldwork accepts one deliberately small, synthetic archive format:
`fitbit-research-export/v1`. It is a local demonstration fixture, not a Google
Takeout format and not evidence that a Google export is supported. The patient
who owns an import comes from the authenticated Fieldwork session; no archive
field can choose a participant, account, study, or device.

The patient upload route, mock source connection, sample download, and sample
generator are available only when `DEMO_MODE=true` in a non-production
environment. Production startup rejects demo mode. Outside demo mode, these
routes report that synthetic collection is unavailable; they do not silently
substitute mock observations for a live provider. The worker also refuses a
previously queued synthetic archive when the same mode guard is no longer true.

## Archive layout

A ZIP contains exactly these four regular members, with no directories:

```text
manifest.json
steps.ndjson
heart-rate.ndjson
sleep.ndjson
```

Each member must use ZIP_STORED or ZIP_DEFLATED compression. LZMA, BZIP2, and
other ZIP compression methods are rejected before any member is read.

`manifest.json` is a UTF-8 JSON object with exactly these fields:

```json
{
  "format": "fitbit-research-export/v1",
  "synthetic": true,
  "source": "fixture label up to 240 characters",
  "files": {
    "steps": "steps.ndjson",
    "heart_rate": "heart-rate.ndjson",
    "sleep": "sleep.ndjson"
  }
}
```

The three NDJSON files contain one JSON object per nonempty line. Unknown
fields are rejected so a fixture has a stable reviewed shape.

### `steps.ndjson`

Each record has `start_time`, `end_time`, `start_utc_offset_seconds`,
`end_utc_offset_seconds`, and `count`. `source_key` is optional and
`source_revision` is optional (default `0`). Times are ISO-8601 strings with an
explicit UTC offset. The offset fields are integer seconds and must exactly
match their corresponding time strings. `count` and `source_revision` are
non-boolean integers in `[0, 9223372036854775807]`.

```json
{"start_time":"2026-03-08T09:00:00-07:00","end_time":"2026-03-08T09:30:00-07:00","start_utc_offset_seconds":-25200,"end_utc_offset_seconds":-25200,"count":500,"source_key":"walk-2026-03-08-0900","source_revision":1}
```

### `heart-rate.ndjson`

Each record has `sample_time`, `utc_offset_seconds`, and
`beats_per_minute`. `source_key` and `source_revision` follow the step rules.
`beats_per_minute` is a non-boolean integer in the same signed-64-bit range.

```json
{"sample_time":"2026-03-08T09:05:00-07:00","utc_offset_seconds":-25200,"beats_per_minute":72,"source_key":"hr-2026-03-08-0905","source_revision":1}
```

### `sleep.ndjson`

Each record has `start_time`, `end_time`, `start_utc_offset_seconds`,
`end_utc_offset_seconds`, `sleep_type`, `processed`, and `stages_status`.
`sleep_type` is `classic` or `stages`; `processed` is a JSON boolean;
`stages_status` is `available`, `pending`, or `unavailable`.

An `available` record must include `stages`, a list of stage objects. A
`pending` or `unavailable` record cannot include stages. A stage has
`start_time`, `end_time`, `start_utc_offset_seconds`,
`end_utc_offset_seconds`, and `stage_type`; supported values are `awake`,
`deep`, `light`, `rem`, `asleep`, `restless`, and `unknown`. Stages must fall
inside their session and cannot overlap. `source_key` and `source_revision`
follow the rules above.

`summary` is optional. If supplied, it is an object containing any of
`duration_minutes`, `asleep_minutes`, and `awake_minutes`; all are
non-boolean nonnegative signed-64-bit integers. `asleep_minutes` is the only
summary value used for the daily sleep duration.

```json
{"start_time":"2026-03-07T23:00:00-08:00","end_time":"2026-03-08T07:00:00-07:00","start_utc_offset_seconds":-28800,"end_utc_offset_seconds":-25200,"sleep_type":"stages","processed":true,"stages_status":"available","summary":{"asleep_minutes":420},"source_key":"sleep-2026-03-08","source_revision":1,"stages":[{"start_time":"2026-03-07T23:00:00-08:00","end_time":"2026-03-08T02:00:00-08:00","start_utc_offset_seconds":-28800,"end_utc_offset_seconds":-28800,"stage_type":"light"},{"start_time":"2026-03-08T03:00:00-07:00","end_time":"2026-03-08T07:00:00-07:00","start_utc_offset_seconds":-25200,"end_utc_offset_seconds":-25200,"stage_type":"deep"}]}
```

The sample archive generator uses this exact contract:

```sh
cd backend
DEMO_MODE=true /opt/homebrew/bin/uv run --frozen fieldwork generate-sample-archive \
  --output /tmp/fieldwork-sample.zip --seed lab-demo
```

## Parser and request limits

The upload middleware applies the configured request limit before Starlette
parses multipart fields; its default and maximum are 16 MiB. The parser also
enforces a 16 MiB archive limit, four members, 8 MiB per member, 24 MiB total
expanded bytes, a 200:1 per-member expansion ratio, 64 KiB per line, and
100,000 total records. It reads ZIP members directly and never extracts them.

Absolute paths, backslashes, `.` or `..` components, duplicate names,
directories, symbolic links, unsupported ZIP compression, malformed or
excessively nested JSON, unbounded numeric values,
non-finite JSON constants, booleans where integers are required, and unknown
fields are rejected. Offsets are bounded to ±18 hours. Step and sleep intervals
must be positive and no longer than 36 hours. A receipt can retain a controlled
member/record/overlap explanation, but never raw payload text, a storage path,
an external account identifier, or an exception traceback.

## Normalization and current publication

Every observation preserves its UTC instant, supplied offset, source logical
key, source revision, and source provenance internally. Daily assignment is
fixed: a step belongs to the start local date, a heart-rate sample to its sample
local date, and a sleep session to its end local date. Two repeated local-clock
hours with different UTC instants remain distinct observations.

An omitted measurement remains absent; a recorded zero step count remains a
zero observation. Repeating an identical raw upload for one participant is
idempotent. A newer source-key revision replaces that key's current row or full
sleep stage set. If that revision crosses a local-date boundary, the former
partition/summary or sleep-day summary is rebuilt or removed together with the
new one. Prior immutable revisions remain available for a later reproducible
export layer.

Before source-key replacement, Fieldwork qualifies the logical source origin on
the server. A connected sync uses its provider plus private connection ID; an
upload uses a stable SHA-256 namespace derived from its declared archive
label/origin. The raw contribution ID is never part of that namespace, so a
later upload can revise its own observations while an upload cannot replace a
same-named connected-provider observation. These private identities are not
API fields.

Cross-source reconciliation never sums overlaps. Exact equivalent step
intervals, heart-rate samples at the same UTC instant, and sleep sessions with
the same UTC start/end can collapse to one canonical current observation while
preserving all internal source lineage. Exact conflicts choose the smallest
semantic SHA-256 digest deterministically and increment a conflict flag/count;
partial step or sleep overlap rejects the whole publication with an actionable
error. If equivalent sleep sources report different end-local dates, the one
deterministic canonical session supplies the visible end date and the duplicate
date's current summary is removed; when that canonical source later moves, the
formerly hidden peer date is rebuilt together with its summary. Equal timestamps
alone are not a source logical identity.

The same logical source key and revision can also disagree. Fieldwork retains
the deterministic semantic winner, marks it conflicted, and merges both input
lineages regardless of arrival order. Step and heart-rate source snapshots are
repointed to that winner. Sleep creates a new immutable successor revision with
the selected full session/stage payload and merged lineage; it never changes an
older sleep revision in place.

Heart-rate daily mean is `sum(recorded bpm) / observed sample count`: every
observed sample has equal weight, and it is never substituted with resting HR.
The sleep daily value is decimal minutes asleep, while `observed_count` is the
number of canonical sleep sessions. A valid `asleep_minutes` source summary is
preferred. Without one, Fieldwork derives duration only from a complete,
contiguous, non-overlapping available stage set: `light + rem + deep` for
stages, or `asleep` for classic sleep. Unknown stages, missing coverage, and
pending/unavailable sessions without an authoritative summary yield a null
daily duration rather than an invented zero.

Current raw metrics are immutable, zstd-compressed typed Parquet files beneath
the private `normalized/` root. Raw archives/responses are beneath `raw/`, and
future exports use `exports/`. Database rows store only server-generated
relative paths. Directories created by Fieldwork are mode 0700 and files mode
0600, independent of a permissive process umask.

Canonical partitions intentionally hold only the displayed observation. A
separate immutable typed Parquet source-snapshot batch preserves every current
source candidate, including an equivalent or conflicting candidate that loses
canonical precedence. The current-source index stores its snapshot row ordinal,
digest, metric time bounds, and private source identity. On a replacement,
Fieldwork reads only the indexed candidates in the affected local-date window
and their fixed-size Parquet row groups, then rebuilds all affected current
partitions and summaries atomically. Snapshot relative paths and digests remain
internal recovery-inventory data; they are never sent in receipts or APIs.

Each Parquet row carries server-derived input lineage `(provenance,
raw_contribution_id)` internally. Rebuilt partitions and summaries aggregate
that lineage; a mix of provider types is marked `mixed`, and a scalar raw
contribution reference is set only when exactly one raw contribution remains.
Each raw contribution also records its actual `is_synthetic` classification
separately from its acquisition kind: an `upload` describes how Fieldwork
received content, not whether the observations are real. The currently
supported upload and mock paths explicitly assign `true`; a future acquisition
path must assign its own value rather than relying on a database default.
For a pre-existing queued upload that lacks the field, the worker assigns it
only after the strict archive parser verifies `manifest.synthetic=true`; an
unclassified contribution cannot be published, queried, or exported.
User-controlled archive source labels do not determine provider provenance.
Paths, external resource names, account IDs, device IDs, and raw identifiers
are not API response fields.

`publish_contribution(...)` is the reusable atomic publication entry point.
`select_current_dataset(session, participant_id, metric, local_date)` returns a
partition and its matching summary in one joined SQL read, and
`select_current_sleep_sessions(session, participant_id, local_date)` returns
canonical sleep sessions with their contributing immutable revision IDs and
lineage. These are the Stage 3 seed/export integration boundaries. Daily-only
demo history uses `publish_demo_daily_summary(...)`, explicit
`demo_summary` provenance, no raw partition, and a null raw observation count.
Publishing raw data for the same date/metric replaces that demo-only current
summary atomically.

To keep reconciliation bounded, Fieldwork indexes current source logical
identities. It writes only direct old/new source dates and their three-neighbor
impact window, while loading one additional three-neighbor read-only context
halo to complete every physical group touching those writes. The 36-hour
interval cap and ±18-hour offset cap make this sufficient without recursively
expanding into a whole-participant pass. There is a 200,000 current-source-row
SQL-capped limit per publication context. Native raw history across a full
three-year participant record has not been benchmarked; the planned three-year
demo history remains daily-only except for selected raw windows.

## Provider boundary

The deterministic mock provider emits this archive format and follows the same
parser, normalization, publication, provenance, and authorization path as an
upload. It is visibly marked mock and requires explicit non-production demo
mode.

The Google Health v4 adapter maps only the supported raw `steps`, `heart-rate`,
and `sleep` streams. It supports the ordinary list endpoint and the reconciled
`GET /v4/users/me/dataTypes/{dataType}/dataPoints:reconcile` endpoint. Every
reconciled request fixes `dataSourceFamily` to
`users/me/dataSourceFamilies/google-wearables`, so it includes tracker-device
data and excludes manually logged data. Pages cap steps/heart-rate at 10,000
and sleep at 25; the adapter also caps a response body at 8 MiB, a request at
100 pages, and a result at 100,000 points. It streams and bounds each body
before JSON decoding, refuses redirects, rejects repeated continuation tokens,
and exposes no request URL, token, raw body, metadata, or private identifier in
an error.

`build_google_health_filter(data_type, start, end)` accepts only aware,
positive datetime ranges and emits quoted UTC half-open filters. It uses
`steps.interval.start_time`, `heart_rate.sample_time.physical_time`, or
`sleep.interval.end_time` as required by the raw stream. Google serializes
Timestamp values as UTC `Z` values, with observed offsets supplied separately
(for example `heartRate.sampleTime.utcOffset` for HR). Each offset is required;
whole-second Duration forms such as `"0.000s"` are accepted, but a real
fractional offset or a missing offset is rejected rather than defaulted to UTC.
The mapper computes local dates from the UTC instant plus that observed offset;
it does not require a textual timestamp offset match.

A present valid steps interval whose `count` is omitted is Google's true-zero
representation and is normalized as zero; an absent interval is still absent.
Raw int64 values accept lossless ProtoJSON string, integer, or integral finite
float representations, then enforce steps `[0, 1000000]` and raw HR `[1, 300]`.
Aggregate heart-rate values are not substituted for raw samples. Standard data
point `name` and reconciled `dataPointName` identities are SHA-256-hashed before
they become an internal source key. Sleep revision times are read from
`sleep.updateTime` / `sleep.createTime`; unknown sleep types remain unsupported.
Google's `stagesStatus` is a STAGES-algorithm outcome: a processed CLASSIC
session with actual ASLEEP/RESTLESS segments remains available even when that
outcome is `REJECTED_*`; unprocessed sessions remain pending.

The opt-in application integration binds one private health identity to one
participant, stores encrypted refresh grants and collects only actually granted
measurement scopes under current lab-supplied consent. A job reconciles today and
one historical UTC day, advancing its historical cursor only in the successful
publication transaction. Complete successful physical windows replace that source's
current candidates, including removals and logical-key moves. An ungranted stream
is not an empty snapshot. Any requested stream/window failure preserves all prior
current data and cursor state. Immutable source snapshots, partition revisions and
sleep revisions remain available for lineage. Heart-rate reconciliation reads one
local day and exact timestamp peers at a time, retaining the existing per-batch
memory guard as history grows. [Google setup](GOOGLE_HEALTH_SETUP.md) describes
configuration and the collection/revisit cadence.

`scripts/google-health-probe.py` remains a separate operator-only, memory-only
schema diagnostic that never publishes into the application. Runtime capability
metadata reports Google availability only when explicitly configured in a
non-demo installation.

The sleep fallback follows the [Google Health v4 sleep summary
reference](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints#Sleep.SleepSummary): classic summaries count ASLEEP time, and staged
summaries count LIGHT, REM, and DEEP time.

## Research queries and patient data reads

All health-data responses and export downloads use `Cache-Control: no-store`.
Researcher reads begin by authorizing the explicitly selected active study; an
admin role, a patient relationship, membership in a different study, or a
known participant UUID cannot substitute for that relationship. The selected
participant must have active, eligible enrollment, sharing enabled, and a
latest granted consent in that same study. Researcher payloads contain only
participant codes and opaque revision IDs. They never contain names, emails,
provider account/device identifiers, archive labels, source logical keys, or
private paths.

Research data routes are under `/api/research`:

```text
GET /studies
GET /studies/{study_id}/participants
GET /studies/{study_id}/cohort-available-range
GET /studies/{study_id}/cohort-coverage
GET /studies/{study_id}/cohort-date-coverage
GET /studies/{study_id}/comparison
GET /studies/{study_id}/participants/{participant_id}/available-range
GET /studies/{study_id}/participants/{participant_id}/daily
GET /studies/{study_id}/participants/{participant_id}/coverage
GET /studies/{study_id}/participants/{participant_id}/detail-dates
GET /studies/{study_id}/participants/{participant_id}/intraday/steps
GET /studies/{study_id}/participants/{participant_id}/intraday/heart-rate
GET /studies/{study_id}/participants/{participant_id}/sleep
```

`cohort-coverage`, `cohort-date-coverage`, and `comparison` accept a selected
cohort of at most 100 participant UUIDs and authorize the entire selection in
one study-scoped operation. `cohort-available-range` accepts an optional
selection of at most 100; without one it reports the active authorized cohort
range, bounded to 100 participants. `cohort-date-coverage` returns actual
per-day, per-metric availability cells so a client can render gaps and
daily-only versus stored-detail history. Its response is capped at 50,000
cells; clients request shorter date windows or period buckets when needed.

The patient equivalents live under `/api/patient/data/{daily,coverage,
date-coverage,available-range,comparison,detail-dates,intraday/steps,
intraday/heart-rate,sleep}` and are constrained to the authenticated
participant. Patient self-data stays readable after study withdrawal; it does
not grant researcher access.

Daily and detail-date ranges are inclusive local calendar dates and are capped
at 1,096 days. Detail dates are index metadata and do not read Parquet. Raw
sleep availability comes from canonical session indexes without loading every
stage; raw sleep session counts are nullable when there is no stored sleep
detail, so unknown is not rewritten as zero. Intraday routes read one current
canonical partition and return at most 10,000 plotting points. When a stored
partition exceeds that point limit, the response gives a server-side bounded
aggregation, original observation count, provenance, and aggregation label;
exports still contain every stored row.

Daily rows use date-only values. Intraday and sleep rows use UTC instants plus
their originally observed offsets. Each response supplies units, time basis,
availability meaning, aggregation, provenance or synthetic status, and a
missing-value convention. A missing date or null is not interpolated; a
recorded zero is a value. Coverage means stored current records rather than
wear, adherence, or clinical assessment. Comparison rows expose both
`available_days` (records) and `value_days` (non-null values used in the
calculation), plus units, local-date time basis, source provenance categories,
and `synthetic`, `non_synthetic`, or `mixed` input classification. A reported
heart-rate mean is an unweighted mean of daily observed means and is never
resting heart rate. Pending sleep duration and an unknown session count remain
null.

## Durable cohort exports

Researchers create, list, inspect, and download exports at
`/api/research/studies/{study_id}/exports` and
`/api/research/exports/{export_id}`. Creation validates the requesting
researcher and every selected participant. A separate durable `ExportJob`
queue has PostgreSQL leases, attempts, claim tokens, retry-safe failure state,
and unique private artifact paths for each attempt. The normal worker fairly
chooses due ingestion and export work; exports do not use a fake patient-owned
ingestion job. Admins may inspect safe export receipts and retry final jobs at
`/api/admin/exports`, without seeing artifact paths or health rows.

Generation captures daily-summary revisions, canonical current partitions,
and canonical plus contributing immutable sleep revisions in one
repeatable-read transaction before any export query. `snapshot_at` marks even
an intentionally empty snapshot. The shared worker orders eligible ingestion
and export jobs by `(created_at, id)`; `next_run_at` and expired leases only
control eligibility, so a retry retains its position after backoff.
Authorization is checked again while the worker captures inputs, before
publication, and before download. If any one
selected participant loses the required sharing/consent/study relationship,
the whole job fails; it is never silently reduced. A completed ZIP remains
bound to its captured immutable inputs after later imports.

Daily exports allow up to 100 participants and 1,096 days. Detail exports
allow up to 100 participants and 366 days, with 10,000 partitions, 1,000,000
combined stored rows, 20,000 sleep sessions, and 250,000 sleep stages. Limits
produce a failed receipt rather than a partial downloadable ZIP. CSV members
use standard quoting and neutralize formula-leading textual fields. Predictable
members include `daily.csv`, `input-inventory.csv`, and, for detail requests,
`steps.csv`, `heart-rate.csv`, `sleep-sessions.csv`, and `sleep-stages.csv`.

`manifest.json` records schema/calculation versions, export and generation
time, study and participant codes, dates, measures, resolution, units,
aggregation/weighting, time and offset rules, missing conventions, warnings,
provider categories, and actual synthetic-status categories. It identifies
the inventory CSV by filename, digest, and count rather than embedding a
large in-memory revision array. The inventory records opaque immutable IDs,
input digests, provenance, synthetic status, row counts, and a
`source_lineage_json` value. That frozen value contains only opaque raw
contribution IDs, source content digests, provenance, and the actual synthetic
flag for every contributing source. It makes each output row traceable without
disclosing source labels, keys, account IDs, or filesystem paths. The database
stores the ZIP SHA-256 and byte size; the ZIP does not self-reference its own
digest.

New exports use calculation version `fieldwork-current-v2-utc-duration`.
It records staged sleep elapsed duration from UTC-normalized instants, avoiding
local wall-clock duration changes across daylight-saving transitions. Existing
immutable artifacts retain the calculation version in the manifest with which
they were generated; no stored export is rewritten.

## Fixed synthetic demonstration

`fieldwork demo-bootstrap` is an explicit nonproduction operation. It requires
`DEMO_MODE=true` and never runs at application startup. The fixed seed version
is `fieldwork-demo-v1`, covering 1,096 inclusive calendar days from
2023-03-09 through 2026-03-08, including the 2024 leap day. A fresh primary
`DEMO` study has exactly 100 participants, including `P-DEMO-001` owned by
`patient@example.test`; `admin@example.test`, `researcher@example.test`, and
the patient use the password `fieldwork-demo-only`. The one
`DEMO-SECONDARY` denial fixture is additional and is counted separately.

The seed bulk-inserts deterministic daily steps, mean observed heart rate, and
decimal minutes asleep summaries, including intentional absent days and
recorded zeros. Daily-only rows have `demo_summary` provenance, no raw
partition, and null raw observation counts. Five selected primary participants
also receive seven recent stored raw windows through the normal parser,
ingestion, and publication path. Each window plans 15-minute step intervals
from 07:00 through 19:00 and five-minute HR samples across the same window,
with deterministic gaps and zeros; it includes nightly canonical sleep and
stages. These source-resolution windows replace their corresponding demo
summaries atomically and do not represent continuous native-resolution history.

Persistent seed markers make reruns idempotent. They preserve existing
imports, deliberate pointer removals, enrollment/sharing/withdrawal decisions,
and consent state rather than reactivating or overwriting them. No Google
account, OAuth token, Google Takeout archive, or live collection integration
is created by this seed.
