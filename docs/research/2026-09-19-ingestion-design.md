# Ingestion and publication design

Stage 2 implementation brief. This refines the approved architecture; it is not evidence that ingestion has been implemented or validated yet.

## Synthetic archive boundary

Use a ZIP containing `manifest.json` and known NDJSON measurement files. The manifest identifies `fitbit-research-export/v1`, synthetic/source status, and the file mapping. Steps use interval start/end, integer count, original offsets, and optional source record identity/revision. Heart rate uses observation timestamp, integer bpm, original offset, and optional identity/revision. Sleep uses session start/end, observed offsets, type, processing state, optional source summary, optional stage intervals, and source identity/revision. The implementer defines the exact JSON property names in `docs/data-contract.md` and generates a sample archive from the same contract used by tests.

This is a documented local interchange fixture, not a Google Takeout parser. An unsupported Takeout archive must return a helpful unsupported-format receipt without pretending to ingest it. Never authorize based on an identifier inside an upload; the authenticated participant owns the contribution.

Validate ZIP member names, duplicate members, absolute paths, parent traversal, backslashes, symlinks, compression expansion, member count, allowed content types and line/record limits. Stream request bytes with a hard limit before multipart parsing can spool an unbounded request. Read member content directly rather than extracting untrusted paths. Bound memory by validated batches or documented strict import limits. Errors should identify the affected member/record safely without returning record contents or secrets to operations views.

## Publication and jobs

Raw uploads/responses and generated Parquet files stay in private storage using server-generated relative paths. Database metadata must use relative paths so restore into a new storage root works. Parquet rows carry typed measures, UTC time, local date/offset, logical key, source revision and provenance.

Use immutable dataset revisions and a transactional current-partition pointer (or equivalent partial-unique current index). Lock a participant's publication scope to serialize concurrent imports, preventing lost updates. Validate/stage all affected partitions and sleep revisions, then publish them and matching summaries in one transaction. A failed or revoked job leaves the prior visible dataset intact. Record content digests and row counts; an export can reference older immutable versions.

Jobs have durable state, attempt count, next attempt time, lease deadline and an unguessable claim token. Recover expired leases. Every heartbeat, final publish and completion must verify that this worker still owns its claim; a stale worker cannot publish after a replacement worker succeeds. Processing should extend leases at bounded checkpoints. Transient retries are bounded and delayed; invalid input produces a final actionable failure. Admin retry uses the same authorization and validation checks as first processing.

Check active user/participation before fetch and again at publication. Scheduled jobs use the separate worker process; request-serving API processes never start schedulers. Connections can disconnect independently of sharing. Withdrawn or otherwise disallowed participation stops further collection, and completed exports lose download permission when their required sharing grant is removed.

For multiple studies, collection requires at least one eligible, active, consented and sharing enrollment in an active study. Withdrawal removes the particular study's access; collection stops when no qualifying study remains. A disconnected source cannot collect even if another enrollment qualifies. Do not describe a single-study withdrawal as stopping all collection while the participant still shares with another study.

## Reconciliation rules

Repeated identical contributions are idempotent per participant. A source logical record key with a newer revision replaces its earlier version; equal timestamps alone are not an identity guarantee. Equivalent measurements from recognized overlapping sources can be collapsed for analysis with lineage retained. Conflicts must have a deterministic, documented decision and a visible conflict flag/count; overlapping step intervals must never be silently added. If an ambiguous partial overlap cannot be resolved without inventing observations, reject that publication with an actionable issue and preserve the previous data. Sleep updates replace the complete session revision, including its stage set, rather than appending duplicate stages.

Local-day assignment follows observed offsets. Daily sleep is associated with the local date the session ends. Missing data remain absent/null; recorded zero steps remain an observation. Daily HR arithmetic means must state their weighting (observed samples), and must not be labeled resting heart rate. Stage durations are available only when source stages support the calculation; do not fill absent stages with zero.

Keep raw external account/device identifiers private. Research responses and manifests may use internal UUIDs, participant codes, source type, digest and revision references, but should not leak Google account IDs embedded in resource names or raw source filenames. Preserve full raw provenance privately for later authorized debugging.

## Daily-only demonstration history

The next stage seeds three years of synthetic daily history for 100 participants, but only selected recent windows have raw detail. Allow a daily summary revision to exist with explicit `demo_summary` provenance and no underlying raw partition. Do not fabricate empty partition files to satisfy a foreign key, and do not invent a raw observation count. Expose daily-summary availability separately from intraday availability. A raw export includes only stored observations and its manifest explains omitted daily-only history; a daily export can include those clearly marked synthetic summaries. When an actual import publishes a date/measure, its derived summary and raw-detail availability supersede that date's demo-only summary together.

## Provider scope for the overnight build

The mock source is a real persisted connection with scheduled and manual worker sync, emitting deterministic synthetic observations through the same normalization/publication path as uploads. Connect/disconnect/status never imply a live Google account.

The real Google Health boundary is disabled until explicitly configured. Implement and test its current data mapping and bounded HTTP pagination using controlled responses. A lack of OAuth setup must result in an explicit unavailable response, never a mock fallback. The overnight release is not required to invent working credentials or claim live OAuth verification. Document exactly which adapter/OAuth parts exist and which remain to be wired or validated; mock functionality must be complete.

Reference details and official sources are in `2026-09-19-build-contract-notes.md`. Sleep filter uses end time; heart-rate filter identifiers use snake case. Configure only activity/fitness, health-metrics and sleep read scopes when live authorization is implemented.
