# Query and export semantics

Design notes for Stage 3; these do not assert implementation or verification.

Use inclusive start/end local dates in the research UI and document that convention in API schemas. Internally an instant range can be half-open, but do not silently mix the two conventions. A step interval belongs to its observed local start date, an HR sample to its observed local sample date, and a sleep session to its observed local end date. Sleep stage exports include the selected session's original intervals even if they extend into the preceding day. UTC timestamps and original offsets remain available in source-resolution CSVs.

Daily views must distinguish source summary, application-derived summary and independent synthetic demo summary. An arithmetic mean of observed HR samples is not resting heart rate. Cross-day comparisons should say whether they average daily means or weight by observation counts. Missing days are absent/null and never contribute invented zeros. Recorded zero steps count as observed data. Coverage means availability, not evidence of device wear or protocol adherence.

The canonical daily sleep value is decimal minutes asleep, with observed session count stored separately. Prefer a supplied sleep summary; derive duration only from a complete, supported stage timeline. The v4 reference defines classic asleep duration from ASLEEP stages, excluding RESTLESS and AWAKE, and staged asleep duration from LIGHT, REM and DEEP. Pending or unavailable duration remains null; equivalent upload/sync sessions count once. [Google SleepSummary reference](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints#Sleep.SleepSummary)

Capture the selected immutable partition, daily-summary and sleep-session revisions for an export. Use a consistent database snapshot or state precisely when version selection occurs; then read only those immutable inputs. Later imports cannot change an existing export. Permission checks occur when requested, when generated, and when downloaded; completed files remain private. Source IDs in researcher-facing results must not reveal provider account identifiers. Never authorize a file merely because the requester knows its job ID.

The ZIP contains predictable CSV names and `manifest.json`. The manifest records schema/calculation versions, export ID, generation time, study code, participant codes, requested dates, measures, resolution, time conventions, units, missing-value conventions, provenance/synthetic flags, exact input revisions, warnings about daily-only history, output row counts and file digests. Do not place user emails, raw credentials, raw provider account IDs or local absolute storage paths in the manifest. CSVs neutralize formula-leading text fields and use standard quoting/newline behavior.

Daily exports can include clearly labeled synthetic daily-only history. Source-resolution exports contain only stored raw observations; do not generate fake raw data to match the daily history. Empty selections and missing detail receive meaningful results or validation messages rather than misleading all-zero files. If an export exceeds configured resource limits, fail with an actionable status and no downloadable partial archive.

Keep generation in the worker and stream rows/files with bounded memory. API plotting endpoints have explicit point/range limits and use server aggregation, exposing the aggregation and coverage in metadata. User navigation should select available detail dates instead of leaving a valid dataset behind an unexplained blank chart.

## Reproducible demonstration and measurement

Use a documented deterministic seed and calendar anchor for the initial three-year dataset. Persist or fix the anchor so that rerunning the seed does not change the meaning of existing synthetic revisions. Generate in bounded batches, preserve intentional missing days and zero observations, and leave existing enrollment, sharing and withdrawal choices intact. A fresh setup should have exactly 100 primary-study participants, including the documented patient account; any second-study access-denial fixtures are reported separately.

Record actual populated counts by measure, dates, raw partitions, raw rows and sleep stages. Three calendar years can include a leap day; do not silently substitute 1,095 days while labeling the range otherwise. Daily history and selected raw windows must remain visibly distinct in seed output and the handoff.

Measure seed duration, a representative recent coverage query, a three-year daily query, a bounded intraday query, and daily/detail export duration and output size. State machine/runtime versions, cold versus warm conditions, selected participant count and date range. A benchmark of daily summaries and selected raw windows does not establish performance for continuous second-resolution heart rate across the entire cohort history. Keep the benchmark executable and its reported input size checkable.
