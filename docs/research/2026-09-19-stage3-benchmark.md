# Stage 3 local benchmark evidence

This is an actual local synthetic-data run on 2026-09-19. It is not evidence
of Google/Takeout support, a container deployment, a remote deployment, or
continuous second-resolution heart-rate capacity for 100 people across three
years.

The executable runner is `backend/scripts/benchmark.py`. It refuses a database
that already contains a study and a private storage root that already contains
files. It applies the repository migration head, runs the fixed nonproduction
demo seed, and writes a JSON evidence report. The runner does not drop a
database, clear private files, or flush any host-wide cache.

## Reproduction

Create a new, empty PostgreSQL database and empty private root, then run from
`backend`:

```sh
.venv/bin/python scripts/benchmark.py \
  --database-url 'postgresql+psycopg://fitbit_stage3@/fitbit_benchmark_fieldwork?host=/Volumes/Workspace/Projects/Fitbit Dashboard/.worktrees/fresh-build/.local/pgsock&port=56440' \
  --private-storage-root .local/benchmark-private \
  --output .local/benchmark/report.json
```

The command above used the workspace-backed isolated PostgreSQL 14 cluster:

```text
database URL: postgresql+psycopg://fitbit_stage3@/fitbit_benchmark_fieldwork?host=/Volumes/Workspace/Projects/Fitbit Dashboard/.worktrees/fresh-build/.local/pgsock&port=56440
data directory: /Volumes/Workspace/Projects/Fitbit Dashboard/.worktrees/fresh-build/backend/.local/stage3-postgres
private root: /Volumes/Workspace/Projects/Fitbit Dashboard/.worktrees/fresh-build/backend/.local/benchmark-private
report: /Volumes/Workspace/Projects/Fitbit Dashboard/.worktrees/fresh-build/backend/.local/benchmark/report.json
```

The URL has no password. The database, private root, ZIPs, and JSON report are
ignored local evidence preserved for the local UI rehearsal; they are not
repository artifacts.

## Runtime and input size

The runner applied migration head `20260919_0007` and used Python 3.11.12,
SQLAlchemy 2.0.54, PyArrow 19.0.1, and PostgreSQL 14.18 (Homebrew, aarch64).

The deterministic `fieldwork-demo-v1` seed covered 2023-03-09 through
2026-03-08, inclusive: 1,096 calendar days containing the 2024 leap day. It
created 100 primary `DEMO` participants plus one separately counted
`DEMO-SECONDARY` denial fixture. The measured seed duration was 32.155428
seconds.

After publication of five seven-day raw windows, the current indexes contained
327,243 daily summary rows, 6,510 current raw step/heart-rate observations,
35 current sleep sessions, and 140 current sleep stages. The input archives
contained 6,545 raw observations including the 35 sessions. The PostgreSQL
database measured 369,058,595 bytes after the run. The selected raw windows
used 15-minute step intervals and five-minute heart-rate samples with fixed
gaps and recorded zeros; this run returned 140 original HR samples for
`P-DEMO-001` on 2026-03-08.

## Measured workload

The first query values were run in the initial benchmark Python process after
seeding, each through a new SQLAlchemy session. The warm values repeat the
same operation immediately in that process. Neither is a controlled cold-disk
measurement: no filesystem, PostgreSQL, Python, or host cache was flushed.

| Workload | Input | First seconds | Same-process warm seconds | Result |
| --- | --- | ---: | ---: | --- |
| Recent cohort coverage | 5 participants, 2026-03-02 through 2026-03-08 | 0.009682 | 0.003544 | 5 cohort objects / 15 metric coverage rows |
| Full daily query | `P-DEMO-001`, 1,096 days | 0.034082 | 0.044634 | 3,273 canonical daily rows |
| Bounded intraday HR | `P-DEMO-001`, 2026-03-08 | 0.102191 | 0.006354 | 140 displayed / 140 original samples |
| Full daily export | 100 participants, 1,096 days, all metrics | 28.559078 | n/a | 31,339,903-byte ZIP; 327,243 `daily.csv` rows and 327,243 inventory rows |
| Recent detail export | 5 participants, 7 days, all metrics | 0.420499 | n/a | 61,800-byte ZIP; 1,593 steps, 4,917 HR, 35 sessions, 140 stages |

The full daily ZIP SHA-256 was
`eb512a4c23f0d78950f3be886581c098f791efab5e1a0256f06358f974b20873`.
The recent detail ZIP SHA-256 was
`0f89bd6885fc2ab82ea3033b6e6683f65f8271c560fb4f7988cf84709f80a64f`.
Both completed through the durable export worker path, including immutable
input capture, lease fencing, final authorization, and artifact digest
publication.

The checked JSON report holds the exact row counts, durations, export IDs,
artifact sizes/digests, migration runtime evidence, and cache-condition text.

## Post-review export measurement

At code revision `fa70da3d90b8f772f4ea93cae38388b7eb4310ee`, after migration
`20260919_0008`, the main agent measured new exports against the existing seeded
database. The new inventory includes frozen raw source digests and independent
synthetic classification. The original seed and completed artifacts were preserved.

| Request | Elapsed | ZIP bytes | CSV rows |
| --- | ---: | ---: | --- |
| 100 participants × 1,096 days, all daily measures | 39.994852 s | 31,448,776 | 327,243 daily and 327,243 inventory |
| Five participants × seven days, all stored detail | 1.767777 s | 62,785 | 105 daily; 1,593 steps; 4,917 HR; 35 sleep sessions; 140 stages; 245 inventory |

This was a new Python process against a previously seeded and queried PostgreSQL
14 database. Other review tests could run concurrently on isolated schemas of the
same cluster. There was no cache flush, no seed rerun, and no claim of cold-disk,
lab-server, container, or full native-resolution performance. These are observed
runs, not a controlled timing comparison with the earlier measurements.

Independent verification streamed both ZIPs and confirmed artifact digest/size
against DB metadata and the report, every CSV SHA-256 and parsed row count against
the manifest/report, identity-safe headers, and no account email/private path in
the manifests. Every frozen raw source digest/classification matched its database
record; both exports contained the five contributing raw source digests. The
original two artifacts were independently reverified after migration and remain
unchanged.

Evidence retained locally in ignored
`backend/.local/benchmark/post-review-exports.json`. Full daily artifact SHA-256:
`db0f59fa9281c7029708030f90cc9463d1b7860643d2c53ccbdf6e5e02d241c0`.
Detail artifact SHA-256:
`08153da114da2e46352a72a3726c080a23fe93116c7267e39c109f6b6ca9da94`.

## Maximum comparison after the consistency fix

At `b4b8b4592a18169e699dba9c8718394b7ba493c9`, a comparison across all 100 primary
participants, all three measures, and 1,096 days returned 300 descriptive rows
covering 327,243 daily source records in 6.031559 seconds. All outputs were correctly
classified synthetic. macOS reported 193,871,872 bytes of peak resident memory for
the entire fresh Python process, including imports and setup; this is not an
isolated per-query allocation measurement. The database had already been seeded
and queried. Evidence is retained in ignored
`backend/.local/benchmark/post-review-comparison.json`.
