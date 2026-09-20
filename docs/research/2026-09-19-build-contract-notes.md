# Build contract notes

> **Current status:** This document records external-schema research and future
> design intent. The delivered local application uses only the clearly labeled
> mock provider; live Google OAuth, token storage, HTTP transport, and worker
> synchronization are not implemented or verified. See the [handoff](../HANDOFF.md)
> and [validation record](../VALIDATION.md) for current scope and evidence.

This is an implementation aid, not evidence of live API or real export validation.

## Google Health schema check, 2026-09-19

Verified reference details: HR uses `heartRate.sampleTime.physicalTime`, an observed `utcOffset` duration, and an integer-string `beatsPerMinute`. Steps are counted intervals; sleep is a session with optional staged/classic segments, processing metadata, and revision timestamps. Source names may be missing. Preserve UTC instants, observed offsets, source payloads, and optional fields without substituting zero. Stages pending and stages unavailable have distinct meaning. [Data-point reference](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints).

Mapper fixture requirements: the HR offset is nested at `heartRate.sampleTime.utcOffset`. Google timestamps are normally Z-normalized; their textual UTC offset is independent of the supplied observed-local offset. Derive local dates from the UTC instant plus that supplied offset. The synthetic archive's stricter timestamp/offset agreement rule must not be applied to Google responses. Preserve CLASSIC `ASLEEP` and `RESTLESS` stage labels, and take sleep revision timestamps from `sleep.updateTime` / `sleep.createTime`. Controlled mapper tests must use these actual response shapes, including a UTC instant whose observed local date is the preceding day.

List requests use `https://health.googleapis.com/v4/users/me/dataTypes/{type}/dataPoints`, `pageToken`, and return `dataPoints` plus `nextPageToken`. Sleep pages cap at 25; other relevant pages cap at 10,000. Filter fields differ: steps by `steps.interval.start_time`, HR by `heart_rate.sample_time.physical_time`, sleep by `sleep.interval.end_time`. Filtering a sleep session on its start instead of end is incorrect. Use half-open time windows, bounded page loops, and durable checkpoints. [List method](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list). Filter identifiers use snake case while endpoint identifiers use kebab case, confirmed in the [filter guide](https://developers.google.com/health/filters).

Google's migration guide specifies official Google OAuth libraries, offline authorization for refresh tokens, and the separate identity endpoint. Old Fitbit credentials are incompatible. Real mode needs client configuration, state validation, secure token storage, scope checks, refresh behavior, and account binding; lack of credentials must produce an explicit unavailable state. [Authorization](https://developers.google.com/health/migration/data-access).

## Application reconciliation policy to implement

1. Keep raw source material and a content digest. An identical archive for the same participant is an idempotent reimport.
2. A normalized observation carries a source identity, measurement, interval/sample time, local offsets, source logical key where available, value, and source revision. Never trust an archive-supplied participant ID as authorization.
3. Same logical source/key with newer source revision supersedes older data. Equal timestamp alone does not imply equivalence. Equivalent values from known overlapping sources may collapse into one analytical observation with lineage retained. Conflicts choose a documented deterministic winner and expose a conflict flag, never add duplicate step counts.
4. Sleep updates replace the complete session revision, including stages, while earlier revisions remain referencable by an export. Daily summaries tied to partitions should be published in the same transaction.
5. Stage new files privately, publish current indexes atomically, and retain immutable revision references for exports. A failed import cannot partly change the visible timeline. Query/export authorization is independent of the fact that a file exists.

## Visual and interaction brief

Product name: **Fieldwork**. Descriptor: **Wearable research workspace**. The name is a local product identity, not a registered brand claim. Use restrained original code-native design rather than Fitbit branding.

Theme: warm paper (`#f5f5f0`), white panels, dark green-black text (`#182c29`), teal (`#16665b`), muted sage surfaces, ochre for needs-attention, dark slate for chart secondary series. System sans or locally bundled font, strong numeric alignment, visible focus ring. Sidebar about 240px on desktop; top header shows study context and a persistent synthetic-demo label. Main content uses a generous title block, compact metric strips, then a dominant useful visualization/table. Avoid filling the viewport with repetitive rounded cards.

Researcher landing: small uppercase workspace eyebrow, “Study overview” title, date range controls, study name; summary shows participants with observed data and metric-specific availability rather than a made-up readiness score. Dominant coverage matrix: participant rows, days/period columns, meaningful legend, metric tabs. Secondary recent collection activity and plain-language data notes. Participant names/emails never shown in researcher workspace. A participant link opens a complete timeline with daily bars/lines, day selector, intraday chart, sleep stages and availability messages.

Patient landing: friendly “Your contribution” title, current connection/import state, two prominent contribution actions, three personal trend panels. Contributions explains each upload job outcome and shows sample-download instructions. Data boundaries are explicit: “Synthetic demonstration. No Google account is connected.” New invitations start with a clear participation review. Sharing lists studies and the consequence of pausing/withdrawing before the action.

Admin landing: practical study table, people/access invitations with copyable local links, operational queue and safe audit trail. The UI should explain why admins cannot open participant measurements without an authorized researcher membership.

Controls must work. Show inline validation and action-specific pending/error feedback, preserve selection during refresh, handle session expiration, and cancel stale async results when study/date changes. No chart interpolates across missing days. A phone view should prioritize contribution actions and stack panels; researcher wide tables may have a clearly bounded horizontal scroll region. Native form labels, heading order, keyboard operability, reduced motion, and useful chart summaries are required.

Calendar dates returned by the API must render as those dates, without browser-time-zone conversion shifting them backward. Format date-only strings explicitly. Intraday charts must label their time basis (UTC is an acceptable first-release choice), keep chronological instants distinct across offset changes, and expose original offsets in detail/export. Daily HR means must never be titled “resting heart rate.” Accounts with no currently active workspace receive an explanatory access state with sign-out, rather than a blank shell or a guessed role.

## Acceptance scenarios for later browser pass

- Patient signs in, reads synthetic status, downloads sample, uploads it, waits for a genuine durable receipt, and finds its dates/metrics in My data.
- Patient connects mock source, sees queued/successful sync, disconnects; worker no longer schedules it.
- Researcher sees only assigned studies/codes, changes date and metric, selects participant/day, inspects intraday/sleep and exports a matching ZIP manifest.
- Researcher denied a previously permitted export after participant withdrawal or membership revocation.
- Admin creates study/invitation, copies link, and can inspect safe job failures/audit events. The new invite can be accepted in an isolated test identity.
- Each workspace works at desktop and 390px phone width; forms and primary navigation work by keyboard; errors are visible and recoverable.

This brief is subordinate to the approved requirements and actual API contract. Routine visual details can be adjusted during browser QA.
