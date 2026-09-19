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

The Google Health v4 adapter currently contains a controlled schema mapper and
bounded HTTP pagination only. It maps step intervals, heart-rate sample times,
sleep intervals/stages, optional data-point names, original offsets, and
`sleep.summary.minutesAsleep`; it caps steps/heart-rate pages at 10,000 and
sleep pages at 25. Google serializes Timestamp values as UTC `Z` values, with
observed offsets supplied separately (`heartRate.sampleTime.utcOffset` for HR).
The mapper computes local dates from the UTC instant plus that observed offset;
it does not require a textual timestamp offset match. Sleep revision times are
read from `sleep.updateTime` / `sleep.createTime`. Google's `stagesStatus` is a
STAGES-algorithm outcome: a processed CLASSIC session with actual
ASLEEP/RESTLESS segments remains available even when that outcome is
`REJECTED_*`; unprocessed sessions remain pending. No OAuth flow, token
storage, credential transport, account linking, or live worker wiring exists.
Runtime capability metadata therefore reports live Google collection
unavailable, and production refuses `GOOGLE_HEALTH_ENABLED=true` instead of
pretending a mock source is live.

The sleep fallback follows the [Google Health v4 sleep summary
reference](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints#Sleep.SleepSummary): classic summaries count ASLEEP time, and staged
summaries count LIGHT, REM, and DEEP time.
