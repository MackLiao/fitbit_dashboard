# Fresh Fitbit research platform — proposed direction

> **Current status:** This is historical product-direction context. See the
> [handoff](../HANDOFF.md) and [validation record](../VALIDATION.md) for the
> implemented local scope and evidence. The current delivery uses mock data;
> live Google OAuth, token storage, transport, and worker synchronization remain
> unimplemented and unverified.

Status: product and architecture direction approved by the user on 2026-09-19. Confirmed decisions: fresh architecture, UI, and experience; uploads and automatic synchronization at launch; deployment on a lab-managed server with a secure access URL; steps, heart rate, and sleep, including available intraday and sleep-stage detail. The user intends an overnight implementation session; integration access, deployment readiness, and remaining operational choices are being clarified in `2026-09-19-overnight-preflight.md`.

Overnight delivery clarification: build the complete local application, tests, and lab deployment package using mock data, as explicitly requested because Google integration credentials are not yet available. The ultimate live-launch scope remains both uploads and automatic synchronization; the overnight delivery must label its mock provider and disclose unverified live Google and actual Takeout compatibility.

Scale clarification: design for approximately 100 participants and three years of history. Use PostgreSQL for relationships, jobs, provenance, partition indexes, daily summaries, coverage, and sleep sessions/stages; use private compressed Parquet partitions for high-frequency steps and heart-rate records. This is a physical-storage refinement to preserve source detail while keeping queries and imports bounded. Performance claims must identify the tested data volume.

This direction supersedes the earlier recommendation to adapt existing UI components. The two old repositories provide research context only. The new application will have its own code, data contracts, navigation, and visual system.

## Product purpose

Help participants contribute usable wearable data and help researchers understand, inspect, and export the data they are permitted to use. Make collection progress, data gaps, and sharing boundaries visible.

## Three experiences

| Role | Home screen answers | Primary actions | Navigation |
| --- | --- | --- | --- |
| Patient | What do I need to do? Was my contribution received? Who can use it? | Review participation, contribute data, resolve an import or connection issue, review sharing | Overview, My data, Sharing, Account |
| Researcher | Which study am I working in? What data are available? What requires attention? | Select participants and dates, inspect coverage, explore measurements, prepare an export | Study overview, Participants, Explore, Exports |
| Admin | Who has access? Which studies and collection jobs need attention? | Manage accounts, role assignments, study membership, ingestion failures, audit history | Studies, People and access, Data operations, Audit |

Patient screens should work comfortably on a phone. Researcher screens should prioritize desktop tables and timelines while remaining usable at narrower widths. A person with multiple authorized roles can switch workspace; switching never grants additional permissions.

## UI direction

Recommend a quiet research workspace: warm neutral surfaces, dark readable text, a restrained teal accent, generous spacing in patient flows, and denser tables in researcher views. Use explicit text labels alongside status colors, visible keyboard focus, and clear empty/error/loading states.

Two alternative visual directions are a compact operational console, favoring dense tables, or a personal wellness dashboard, favoring individual trends. The proposed research workspace can serve both participants and researchers without making either the organizing model for everyone.

The researcher landing page should focus on the selected study, participant coverage over time, and actionable collection issues. Do not invent readiness scores or equate absent records with device non-wear. Patient screens should show plain-language receipt states such as uploaded, processing, ready, or needs attention.

## Proposed first screen flows

### Patient

1. Accept a study invitation and sign in. Confirm study eligibility and complete or verify the approved consent process before asking for data access. Show the study name and sharing explanation; distinguish an externally recorded consent from consent collected in this application.
2. Choose **Connect Google** or **Upload an export**. Both remain available from **My data** after setup.
3. Land on **Overview**: contribution status, date coverage, last successful collection, and a clear next action if anything needs attention. Show “processing” separately from “ready.”
4. Use **My data** to inspect steps, heart rate, and sleep records and contribution history. Use plain descriptions and measurement units; preserve gaps in the visual presentation.
5. Use **Sharing** to see the studies receiving data and manage participation. Show the consequences of disconnecting a source separately from withdrawing study participation.

### Researcher

1. Choose an assigned study. Keep the study and date range visible in the workspace header.
2. Land on **Study overview**: a participant-by-date coverage grid with a steps/heart-rate/sleep selector, collection issues, and links to participant detail. Define coverage per measurement; do not use a single unexplained completeness percentage.
3. Open a participant timeline with separate measurement panels and a shared date selection. Selecting a day exposes intraday steps and heart-rate observations; selecting a sleep session exposes stage intervals when present.
4. Open **Explore** to compare selected participants and date ranges using basic descriptive views. Include the displayed aggregation and time basis. Advanced statistical workflows remain a later extension.
5. Open **Exports**, choose participants, measures, dates, and available resolution, review the selection, then generate a dataset. Supply CSV files and a manifest with units, time conventions, filters, data versions, and calculation definitions. Record the job and recheck access at download.

### Admin

1. Land on **Studies** with enrollment and operational status.
2. Use **People and access** to invite people and assign study-scoped permissions. Account administration and access to identifiable measurements are separate capabilities.
3. Use **Data operations** to inspect failed imports, retry recoverable jobs, and see connection problems without revealing source credentials.
4. Use **Audit** to review role changes, membership changes, contributions, and exports.

Every flow needs an explicit no-data state, an in-progress state, an actionable failure state, and a successful result. Tables should support keyboard navigation and status indicators must include text.

## Architecture alternatives

1. **Recommended: one modular backend plus a separate job worker.** One web client, one API codebase, one primary database, and private file storage. Separate domain modules make future changes manageable while fitting a small lab deployment.
2. **Managed cloud services.** An alternative considered and not selected for launch. Revisit only if the lab-hosting decision changes.
3. **Multiple independently deployed services.** Useful if separate teams or major scale require them; adds deployment and coordination work for the initial application.

Implementation stack: React and TypeScript for the web client; Python and FastAPI for the API and research jobs; PostgreSQL for application data, partition indexes, summaries, and sleep records; private Parquet storage for normalized high-frequency observations. These are fresh implementations, even where technology names overlap the old rebuild. Confirm lab-host capabilities before final deployment and benchmark representative workloads during implementation.

Run imports and exports in a separate worker with durable job state, retries, and duplicate-safe processing. Keep the request-serving API responsive. Use private storage on the lab host, behind an interface so hosting can change later.

## Confirmed deployment: lab-managed server

The application will be reached through a secure HTTPS URL and run on lab-managed infrastructure. The exact hostname, network reachability, and server operating system still need to be established; this decision does not itself authorize deployment or network changes.

Proposed deployment boundaries:

- **HTTPS gateway:** serve the web client and route API requests under one origin. Terminate TLS here or use the institution's existing HTTPS gateway. Configure archive-size and timeout limits alongside the upload flow.
- **Application API:** authenticate sessions and enforce role, participant, study, and sharing boundaries. Serve the browser and accept upload jobs; keep long-running processing in the worker.
- **Background worker:** process archives, synchronize with Google over outbound HTTPS, reconcile records, and prepare exports. Persist job progress and retry state so work can recover after a restart. Run scheduled collection in this worker rather than starting a scheduler in each API process.
- **PostgreSQL:** store application relationships, measurement partition indexes, summaries, sleep records, job state, and audit records. Expose it only to authorized server-side processes.
- **Private file storage:** retain original archives and source payloads, compressed normalized measurement partitions, and generated exports with provenance and defined retention rules. Serve downloads through authorization checks rather than a public directory. Track immutable partition revisions in the database so exports can identify their exact input dataset.
- **Backups and recovery:** back up both the database and retained source files to a separate lab-managed destination. Establish a restore procedure and verify it before launch. Recovery objectives and the backup destination remain operational decisions.

Google integration still requires developer project/OAuth configuration and a registered callback URL. Application hosting and participant-data storage remain on the lab-managed infrastructure. Prefer scheduled outbound synchronization initially; webhook delivery can be evaluated against the lab's network access constraints.

```mermaid
flowchart LR
    B[Patient, researcher, admin browsers] --> H[HTTPS gateway]
    subgraph Lab[Lab-managed server]
        H --> UI[Web client]
        H --> API[Application API]
        API --> DB[(PostgreSQL and durable job state)]
        API --> F[Private files]
        W[Background worker] --> DB
        W --> F
    end
    W --> G[Google Health API]
```

Arrows show primary access paths, not every request/response direction. The API and worker apply the same domain rules. Database and file storage have no direct browser access.

## Domain boundaries

- **Identity and access:** application accounts, authentication sessions, role assignments, and study memberships. Keep application sign-in separate from authorization to retrieve Google health data.
- **Participation:** studies, participants, enrollment, sharing preferences, and versioned consent records. Decide withdrawal and retained-data behavior with the study owners before implementation.
- **Ingestion:** source connections, uploaded archives, import jobs, source records, validation results, and parser versions. Uploaded archives and automatic synchronization use different adapters into a common internal model.
- **Research data:** typed observations and sleep sessions, source provenance, time zones, measurement units, resolution, quality flags, and versioned derived metrics. Preserve missing values separately from recorded zeros. Define merge rules for overlapping uploads and synchronization.
- **Research workspace:** study-filtered queries, participant timelines, data coverage, and exports with filters and dataset/calculation versions recorded.
- **Operations:** audit events, failures, backups, and recovery procedures.

Use internal participant identifiers rather than Google identifiers as the application's primary keys. Keep identifying details separate from the records shown to researchers. Role permission alone is insufficient: each data operation must also satisfy ownership or study membership and the applicable sharing rules. Administration does not automatically grant access to all identifiable measurements.

PostgreSQL supports row security policies, which can provide an additional boundary behind API checks. They require explicit configuration; table owners and privileged roles can bypass them. The application must use an appropriately restricted database identity if this layer is adopted. [PostgreSQL documentation](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)

## First end-to-end workflow to design

Admin creates a study and invites a participant and researcher. After eligibility and the approved consent process are verified, the participant reviews sharing and contributes data. The worker validates and normalizes it. The participant receives a clear receipt/status. The assigned researcher sees its coverage, inspects a measurement, and exports a permitted dataset. The system records the import, access changes, and export.

This workflow should establish the main contracts before expanding to advanced analysis or additional metrics. Confirmed initial measures are steps, heart rate, and sleep, including available intraday and sleep-stage detail. Preserve source resolution and make display/export aggregation explicit.

Verification should cover cross-patient and cross-study denial, partial/invalid archives, repeated imports, overlapping sources, source-to-normalized correctness, time-zone boundaries, missing-versus-zero behavior, and export reproducibility. Use synthetic or appropriately de-identified fixtures.

## Confirmed launch requirement: uploads and automatic synchronization

Both methods must be functional at launch. A participant may use either or both; having an active Google connection must not be a prerequisite for uploading an archive.

- **Connect Google:** explain requested data access, obtain authorization, show initial collection progress and available history, then show the last successful synchronization and any action needed to reconnect. Request only the read scopes required by the study. Do not promise a complete historical range before checking actual availability.
- **Upload an export:** guide archive selection, validate the archive, identify supported measurements and date coverage, and show an import receipt including rejected or unsupported content. Support a repeat upload without duplicating already imported records.
- **One participant timeline:** preserve the source and import lineage of each observation. Keep raw records from each source while resolving overlapping observations for analysis. Prefer stable source record identifiers where available; do not assume that equal timestamps imply equivalent records. Conflicting values require a documented reconciliation policy rather than silently summing or overwriting them.
- **Independent status:** a successful upload does not mean the Google connection is healthy, and a connected account does not mean data are complete. Show contribution history, connection state, and measurement coverage separately.
- **Job recovery:** persist progress and retry transient failures. Recheck authorization and study access when an export is generated and downloaded. Stop future synchronization when its authorization is revoked; specify retained-data behavior separately.

Google Health API uses Google OAuth, and existing Fitbit tokens cannot be transferred to it. Its authorization documentation specifies offline access for refresh tokens and a separate identity endpoint. This reinforces treating external connections separately from application accounts. [Google authorization documentation](https://developers.google.com/health/migration/data-access)

Before finalizing importer contracts, inspect a representative archive and representative current API responses for each selected measurement. Record units, resolution, timestamps, identity fields, missing-value semantics, and duplicate/revision behavior in a source-to-internal mapping.

## Confirmed launch measurements and schema direction

Google's current API models steps as interval counts, heart rate as timestamped samples, and sleep as sessions with optional stage segments. Its catalog lists one-minute steps storage and one-second heart-rate storage. Those resolutions do not guarantee complete observations at every interval. [Data types](https://developers.google.com/health/data-types), [resource schema](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints).

The proposed application model follows those distinctions:

| Measure | Internal representation | First UI | Export |
| --- | --- | --- | --- |
| Steps | Interval start/end, count, source, quality, observed offsets | Daily bars and intraday detail | Original intervals and explicitly defined daily aggregation |
| Heart rate | Sample timestamp, bpm, source, quality, observed offset | Daily trend and intraday series with visible gaps | Original observations; label any derived summaries |
| Sleep | Session record with child stage intervals, source, processing state, and quality | Session list and stage timeline | Session summary plus stage intervals |

Store the original source resolution. Any 30-second sleep grid is a derived export with a named conversion rule, not an assumption about the source. Distinguish source summaries from application calculations.

Google's sleep schema exposes processing state and classic/staged types; stage detail is optional. Consequently the UI must distinguish a session whose stages are pending from one whose stages are unavailable. Data-point names are absent for many measurement types, so duplicate detection cannot universally depend on a Google record ID. [Resource schema](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints).

Archive field mappings remain unverified until a representative export is inspected. Use a separate archive adapter; do not assume that Takeout and API payloads share a schema.

## Review boundary and subsequent decisions

The user approved this initial product direction: three workspaces, both contribution methods, the core measurement set, and a lab-hosted architecture. Proceed to implementation preparation without requesting the same design approval again. Resolve the overnight preflight inputs and make routine UI and implementation decisions within this scope.

Overnight defaults: invitation-only email/password login, study-scoped researcher access using participant codes, patient access to personal charts, CSV exports, and no legacy-database migration. Size for approximately 100 participants and three years of history. Later live-launch work requires actual archive validation, Google setup, lab-host verification, and institution-specific consent/retention requirements. Patient uploads may contain historical data without migrating the old database.
