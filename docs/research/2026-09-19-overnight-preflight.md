# Overnight implementation preflight

> **Current status:** This is a historical execution brief. The current local
> delivery and its remaining evidence are tracked in the [handoff](../HANDOFF.md)
> and [validation record](../VALIDATION.md); mock data remains the only supported
> provider mode.

Prepared 2026-09-19. The user approved the product and architecture direction and requested that potential blockers and required inputs be clarified before an overnight build. This document is a readiness record and execution brief, not a claim that the application or a scheduled overnight run already exists.

Confirmed delivery target: complete local application, tests, and a lab deployment package. Remote lab deployment is not part of the overnight target; server credentials are not required now.

Confirmed data access decision: the user does not yet have Google Cloud/Health API/OAuth setup and explicitly instructed the overnight build to use mock data. Build with a clearly labeled synthetic provider. Google credentials and a live consent step are not blockers for this session.

Confirmed sizing input: approximately 100 participants and three years of history. The user supplied no changes to the proposed login/access/export defaults; continue with those defaults for the mock-data build. Institution-specific consent/retention and any mandatory SSO remain items to establish before live research use, not approvals to invent for the demo.

## Approved scope

- New codebase, architecture, UI, and user experience.
- Patient, researcher, and admin workspaces with backend-enforced access boundaries.
- Both patient archive uploads and automatic Google Health synchronization at launch.
- Steps, heart rate, and sleep with available intraday and sleep-stage detail.
- Researcher coverage views, participant timelines, and dataset exports.
- Lab-managed server accessed through a secure URL.
- Proposed direction approved in `2026-09-19-fresh-start-direction.md`; do not repeat its design approval gate.

## User inputs and their effect

| Input | What is needed | Work that depends on it | Work that can proceed without it |
| --- | --- | --- | --- |
| Overnight delivery target | Confirmed: complete local application, tests, and lab deployment package | Remote deployment is outside this run | Local implementation, automated tests, browser flow checks, deployment documentation |
| Google integration | Confirmed unavailable; user requests mock data. Real credentials and a permitted test account can be supplied later | Live OAuth/API verification is deferred | Real provider interfaces and integration code, configuration validation, synthetic provider, synthetic response tests, explicit demo status |
| Representative archive | Optional for this run; supply a synthetic fixture archive. A real authorized export can be inspected later | Validating actual Takeout compatibility and import fidelity remains deferred without a real export | Complete upload/import flow for documented supported fixture layouts, archive limits, parser interfaces, synthetic tests; do not claim universal Takeout compatibility |
| Lab package compatibility | Helpful now: host OS/CPU and whether Docker/Compose is supported. Later deployment needs SSH/access method, memory/storage, deployment directory, hostname, HTTPS termination, and VPN/network details | Actual installation and remote verification are outside this run | Native local runtime and a documented container deployment package with unverified host assumptions disclosed |
| Application login | Proceed with invitation-only email/password accounts; no SSO requirement was supplied | Institution-specific SSO, if later required | Local sessions, role/study authorization, administrator-created invitation links |
| Research protocol | First study's contact, eligibility workflow, approved consent text or external consent-recording process, retention period, withdrawal/deletion rules, Google health research attestation status | Enrollment and collection for real research participants | Configurable consent/version records, eligibility gates, test studies, disabled live enrollment until configured |
| Study size and history | Confirmed: approximately 100 participants, three years of history. Typical archive size remains unknown; default excludes legacy database migration | Final capacity validation on representative data and hardware | Indexed metadata and summaries, partitioned measurement storage, chunked ingestion, bounded queries, configurable limits |
| Repository destination | Optional new repository name and explicit push destination | Publishing source to GitHub | New local repository and commits when implementation begins |
| Transactional email | Optional lab SMTP/service configuration and authorized test recipient | Sending real invitation/password-reset email | Admin-generated invitation links and development mail capture; do not claim mail delivery is configured |

Secret values, patient identifiers, access/refresh tokens, or server passwords should not be pasted into conversation or committed. Ask for file locations, account/project status, or existing access aliases. Treat authorized sample exports as private development inputs and exclude them from Git and public artifacts.

## External prerequisites verified in current documentation

Google Health integration requires a Google Cloud project, enabled API, web OAuth configuration, and permitted scopes. Test-mode refresh tokens expire after seven days; an account must complete user consent for real data access. [Google setup](https://developers.google.com/health/setup)

The launch checklist distinguishes testing from public release and notes OAuth verification can take several days. This is an external release dependency; code completion cannot guarantee its completion overnight. [Developer checklist](https://developers.google.com/health/developer-checklist)

Google's health research policy requires a research attestation including ethics-review documentation and data-use rationale. It also specifies participant eligibility, consent disclosures, retention, and withdrawal/deletion information. Ask for the institution's existing process and approved materials; do not invent a consent policy or infer approval from possession of an OAuth client. These requirements concern live research operation, while software development can use synthetic data. [Health research policy](https://developers.google.com/health/policies/health-api-user-data-and-research-policy)

## Local preflight evidence

- Workspace contains planning documents and is not yet a Git repository.
- Python 3.11.12, Node 25.8.0, npm 11.11.0, uv 0.11.1, and PostgreSQL 14.18 tools are present. Pin supported project runtimes/dependencies during implementation rather than relying on the shell's Node version.
- Docker CLI exists, but its daemon is unavailable. `docker compose` is unavailable. Container execution is not currently verified.
- Native PostgreSQL was initialized in an isolated temporary directory, started with TCP listening disabled, queried successfully over its private socket, and stopped. No existing application database was modified. Thus PostgreSQL-backed local testing has a verified route without Docker.
- Database startup requires an approved sandbox escalation in this environment. Network dependency installation and some runtime commands may also require scoped approvals; exercise required paths before leaving the session unattended. No blanket permission or future auto-approval is implied by this preflight.
- Current reported Codex usage was 7% consumed in the reported weekly Codex window, leaving approximately 93%. This is a point-in-time account-wide snapshot, not a guarantee of capacity for a specific run. No usage reset was consumed.
- For local unattended work, keep the computer on, the app running, networking available, and the project volume mounted. Official documentation explicitly requires the machine and app to remain running for scheduled work with local files. [OpenAI documentation](https://learn.chatgpt.com/docs/automations?surface=app)
- No start time was requested, no automation was created, and the implementation run has not been started by this preflight.

## Proposed defaults to prevent routine interruptions

Use these unless the user's current answers change them. Do not interpret them as replacements for study-specific authorization or consent requirements.

- Invitation-only application accounts, separate from Google health-data authorization; administrator-generated invitation links work without email delivery.
- Multiple studies with explicit memberships. Researchers see study participant codes; access to identifiers is a separate permission.
- Patients may see their own collected records and sharing/connection history.
- CSV dataset exports plus a manifest describing units, time conventions, source provenance, filters, and versions. Start with descriptive charts and coverage; advanced custom analysis code is outside the accepted first release.
- Preserve source timestamps and offsets. Do not use the lab server's local timezone to reinterpret participant observations. Require clarification within the product for uploads whose time basis is ambiguous.
- Historical uploads are supported; migration of the old MongoDB database is a separate, unconfirmed scope item.
- Develop against synthetic fixtures and authorized samples in an isolated database. Any demonstration data is explicitly labeled and separate from real participant records.
- Mock mode is the user's chosen operating mode for this build. Missing Google configuration must not masquerade as live Google connectivity. A successful mock test does not count as a verified live synchronization.
- Use the approved quiet, accessible visual direction and make routine layout, component, and library choices autonomously.
- The deployment target is the user's lab infrastructure. Generic hosted-site scaffolding or publishing defaults do not supersede that explicit choice.

## Mock-data execution contract

- Use a real local database, real application authentication and permissions, real background jobs, real archive processing, and real exported files. Only the external health-data provider and development records are simulated.
- Provide deterministic synthetic steps, heart-rate samples, sleep sessions/stages, multiple participant codes, and multiple studies. Include missing days, partially available measurements, stage-processing states, overlapping records, and retry scenarios.
- Make the mock sync run through the same ingestion and reconciliation boundary as the Google adapter. Show a clear demo-data label in the UI and source metadata, and mark generated exports as synthetic.
- Keep synthetic data and credentials separate from any later live deployment. A live configuration must explicitly disable demo seeding/provider behavior; failed real integration must not silently fall back to fabricated data.
- Implement the Google connection/configuration path and provider boundary against the reviewed API documentation. Test it with controlled responses. Document that real OAuth consent, token refresh, API access, and actual source availability have not been verified.
- Provide sample archives users can upload to exercise the full import flow, plus the exact supported layout. Compatibility with actual Google Takeout exports is not proven by synthetic fixtures and must be stated as unverified until a representative archive is inspected.
- Morning success means a working local application with this declared mock-data boundary, tests, and a lab deployment package. It does not mean a live research deployment or verified Google connectivity.

## Execution organization

### Confirmed agent assignments

The user explicitly selected subagent-driven development and these model/effort settings:

| Responsibility | Model | Reasoning effort |
| --- | --- | --- |
| Main agent: architecture, planning, coordination, integration decisions, and final verification | Current Astra (`gpt-6-astra`) | `xhigh` |
| Implementation subagent | Terra (`gpt-5.6-terra`) | `max` |
| Independent requirements reviewer | Astra (`gpt-6-astra`) | `xhigh` |
| Independent code-quality/final reviewer | Astra (`gpt-6-astra`) | `xhigh` |

Follow `superpowers:subagent-driven-development`. Dispatch a fresh implementer for each bounded task with an explicit brief and no inherited conversation history (`fork_turns: none`). Pass model and reasoning effort explicitly. Run one implementation task at a time to avoid shared-workspace conflicts.

After implementation and its tests, obtain an independent Astra requirements review; resolve findings, then obtain an independent Astra code-quality review. Send necessary fixes to the implementer and re-review before marking the task complete. Perform a final integrated review and fresh end-to-end verification after all stages. User-specified model choices take precedence over the skill's generic cheaper-model recommendations.

The main agent should resolve routine implementation questions and review findings from the approved scope without waking the user. Surface only material scope changes, missing external inputs that block the chosen delivery, or permissions that cannot be resolved through the available approval process. This choice configures the future implementation run; no subagent has been dispatched merely to acknowledge the assignments.

### Capacity design constraint

At a hypothetical uninterrupted sample every second, 100 participants over three 365-day years would produce 9,460,800,000 heart-rate samples. One sample per minute would produce 157,680,000 records. These are sizing illustrations, not a claim about actual device sampling or completeness.

Refine the physical storage behind the approved logical model for that scale:

- Keep accounts, study access, jobs, audit events, data-partition indexes, coverage, and daily summaries in PostgreSQL. Store sleep sessions/stages relationally initially.
- Preserve high-frequency steps and heart-rate observations in compressed typed Parquet partitions, separated by participant and date, in private lab file storage. Keep raw source archives separately. This changes physical storage, not measurement fidelity or the application's access model.
- Use immutable partition revisions with database references, publish a completed revision transactionally, and record revision IDs in exports. Resolve overlapping records through the shared ingestion policy. Do not expose partition paths to clients.
- Check study/participant access before locating files. Stream bounded batches through the API/worker and aggregate for charts on the server. Keep export generation in background jobs with authorized downloads.
- Make backups and retention cover both PostgreSQL and referenced file revisions. Handle partially written files and failed jobs without publishing incomplete measurements.
- Use three-year synthetic daily coverage/summary fixtures for the 100-participant overview, plus representative high-resolution windows for ingestion/query/export tests. Label fixture granularity and provenance; generated daily summaries must not imply that full-resolution source history was imported. Do not manufacture billions of samples merely to populate the demo.
- Report measured performance on the actual benchmark fixture and machine. Full three-year native-resolution capacity remains unproven until tested against representative volume and lab hardware.

Apache Arrow documents Parquet compression and row-group access used for the bounded file-storage approach. [Arrow Parquet documentation](https://arrow.apache.org/docs/python/parquet.html)

Prepare a coordinated implementation plan using the confirmed scope and mock-data boundary, with these focused tracks:

1. Foundation, schema migrations, sessions, role/study access, enrollment/consent records, and audit events.
2. Shared ingestion jobs, private storage, archive import, Google OAuth/synchronization, reconciliation, provenance, and data quality.
3. New patient, researcher, and admin interfaces, including accessible errors and empty states.
4. Research queries, measurement timelines, CSV/manifest exports, and export access checks.
5. End-to-end verification, lab deployment packaging, and operational documentation. Actual lab deployment is outside the selected overnight delivery target.

Build and integrate these as one application. Persist progress and verification results in the repository so a resumed session can continue. If an external dependency blocks one track, continue the independent tracks and record the exact unverified behavior instead of substituting a silent mock or declaring the whole application complete.

## Evidence required for the morning handoff

- Working UI/API/database with reproducible startup commands and seeded test accounts for all three roles.
- Tests demonstrate cross-patient and cross-study denial, revoked membership, and controlled export downloads.
- Import tests exercise actual supported archive fixtures, malformed archives, path traversal/expansion limits, duplicate uploads, retries, time offsets, and missing values.
- Google adapter tests cover consent scopes, refresh/revocation, pagination, rate limits, historical windows, and revised data. Mark real-account checks separately from synthetic integration tests.
- Researcher sees imported test data, explores all three measures, and generates exports whose contents match the selected data and access scope.
- Browser flow checks cover patient onboarding/contribution, researcher exploration/export, and admin membership changes, including narrow screens and keyboard use.
- Build and relevant automated tests pass. Document any target-container or remote-host checks that could not run.
- Provide lab deployment instructions covering HTTPS, Google callback URLs, service restart behavior, and backup/restore. Clearly distinguish package validation from checks that require the eventual lab host. Do not change the legacy deployment.
- Final handoff names completed features, evidence, remaining external dependencies, and any incomplete work candidly. A morning deadline is a target, not a reason to claim unfinished work is complete.
