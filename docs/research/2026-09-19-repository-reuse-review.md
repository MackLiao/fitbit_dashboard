# Fitbit dashboard repository reuse review

> **Current status:** This is a historical source review. Fieldwork was built
> as a fresh application: no legacy runtime, data migration, or copied legacy
> implementation is part of the current delivery. See the [handoff](../HANDOFF.md)
> and [validation record](../VALIDATION.md) for the current scope and evidence.

Reviewed 2026-09-19 to inform brainstorming for a fresh application. These are recommendations, not an approved implementation specification.

## Scope and evidence

- Legacy: [MackLiao/fitbit_dashboard_legacy](https://github.com/MackLiao/fitbit_dashboard_legacy/tree/6b80f3ff43fdc829662376ef360f630b6b13577a), private repository, main snapshot `6b80f3ff43fdc829662376ef360f630b6b13577a`.
- Previous rebuild: [MackLiao/fitbit_dashboard](https://github.com/MackLiao/fitbit_dashboard/tree/5584aca), main snapshot `5584aca`.
- Source review covered application structure, authorization, ingestion, data models, exports, UI components, test sources, and deployment configuration. Neither application was launched and no tests were executed. No live participant data or running deployment was inspected.
- Temporary source snapshots were inspected without changing either repository. Credential values encountered in legacy configuration/documentation are intentionally omitted from this report.

## Recommendation

Build a fresh application around the new requirements, selectively adapting presentation components from the React rebuild. Preserve research workflows from the legacy application as requirements and sample-output specifications. Design the authorization, Google integration, upload pipeline, and internal data model afresh.

This approach retains useful work without making the new platform conform to the previous application's single-user/device/trial assumptions. Continuing the entire rebuild would require replacing much of its core; rewriting every visual component would add work with little benefit.

## Reuse decisions

| Area | Decision | Reason |
| --- | --- | --- |
| React layout, header, cards, table rendering | Adapt | Useful presentation scaffolding; change navigation, terminology, fields, and permission-dependent actions. |
| Heart rate, steps, calories charts | Adapt rendering only | Components currently fetch and interpret legacy Fitbit payloads. Accept normalized, typed chart data instead. |
| Sleep chart | Rewrite data preparation | Light-sleep duration is a placeholder. Preserve the visual concept only. |
| FastAPI route/service/repository separation | Retain architectural pattern | Clear separation remains useful, but concrete repositories and routes assume the legacy schema. |
| CSV exports | Preserve workflow, redesign implementation | Useful research deliverables; current field definitions, missing-value handling, and authorization need revision. |
| Tests and mock database fixtures | Reference and adapt selectively | Useful testing examples, but assertions encode the old behavior and do not establish study isolation. |
| Fitbit client and OAuth callback | Replace | Still target Fitbit Web API and its token exchange. |
| User, trial, role, and access models | Replace | Only an admin boolean; no separate researcher role, study membership, or consent model found. |
| Collection scheduler | Redesign | Current loop retrieves today's data every 15 minutes; needs explicit backfill, delayed-data reconciliation, and import job status. |
| Docker and deployment files | Reference only | Require fresh validation for the chosen database, networking, secrets, TLS, and backup approach. |
| Patient archive uploads | New feature | No patient upload/import pipeline found in either reviewed application. |

## Findings that affect reuse

1. **Data authorization must be rebuilt.** Summary, sleep, intraday, and export handlers authenticate a user but query the requested `user_id` without enforcing ownership or study membership. Repository methods also filter only by the supplied ID and dates. The device WebSocket accepts connections and returns all device statuses without an application authentication dependency. These are source-level findings, not claims about a live deployment. See [summary routes](https://github.com/MackLiao/fitbit_dashboard/blob/5584aca/backend/app/routers/summary.py) and [WebSocket route](https://github.com/MackLiao/fitbit_dashboard/blob/5584aca/backend/app/routers/websocket.py).

2. **The participant dashboard is unfinished.** `DashboardPage` assigns an empty Fitbit user ID. Its summary hook is disabled for an empty ID, and the heart-rate/steps section is conditionally hidden. `SleepChart` always supplies zero for light sleep. See [dashboard](https://github.com/MackLiao/fitbit_dashboard/blob/5584aca/frontend/src/pages/DashboardPage.tsx), [query hooks](https://github.com/MackLiao/fitbit_dashboard/blob/5584aca/frontend/src/hooks/useIntradayData.ts), and [sleep chart](https://github.com/MackLiao/fitbit_dashboard/blob/5584aca/frontend/src/components/charts/SleepChart.tsx).

3. **Research exports need explicit measurement semantics.** Summary exports substitute zero for several absent measurements. Intraday exports use a fixed 1,440-minute layout and collapse timestamps to `HH:MM`. A new dataset should distinguish missing values from recorded zeros and retain dates, time zones, resolution, units, and provenance. See [export implementation](https://github.com/MackLiao/fitbit_dashboard/blob/5584aca/backend/app/services/export_service.py).

4. **Legacy sleep processing contains requirements worth recovering.** The legacy script produces 30-second sleep-stage sequences, handles both classic and stages records, and includes additional summary fields. The newer sleep export only emits a smaller summary. Preserve the research requirement, then validate a new implementation against current source formats; the legacy algorithm itself is not a correctness oracle. See [legacy sleep export](https://github.com/MackLiao/fitbit_dashboard_legacy/blob/6b80f3ff43fdc829662376ef360f630b6b13577a/save_user_sleep.py).

5. **Historical migration is a separate decision.** The existing migration script adds defaults and indexes to the old MongoDB schema; it does not migrate records into a new participant/study/measurement model. Historical imports would need a dedicated mapping and validation process. See [migration script](https://github.com/MackLiao/fitbit_dashboard/blob/5584aca/scripts/migrate_existing_data.py).

6. **Legacy credential material must not carry forward.** Credential-like values are committed in legacy documentation/configuration. Their validity was not checked. If still active, rotate them before reusing that environment; do not copy them into the new project.

## Implications for the new design

- Separate application accounts, participants, studies, study memberships, consent records, and external data connections.
- Enforce ownership and study permissions in the backend for viewing, exporting, and live updates.
- Route archive uploads and Google synchronization through source-specific importers into a common research schema. Preserve source records, parser versions, import provenance, and duplicate-detection information.
- Make charts consume normalized application data rather than vendor response objects.
- Start researcher functionality with data completeness, participant/date filtering, basic trends, and reproducible exports. Advanced analysis can follow.
- Preserve sleep-stage detail if it is required by the studies; do not infer current Google availability or resolution solely from legacy code.

Google identifies [Google Health API](https://developers.google.com/health/about) as Fitbit Web API's successor and lists September 2026 for legacy retirement. The new integration should use its [current data mappings](https://developers.google.com/health/migration/api-specifications). Archive import schema still needs validation against a representative export.

## Decisions still open

- Whether release one uses uploads, automatic synchronization, or both.
- Whether existing historical participant records must be available at launch.
- Which measurements and resolutions researchers require, especially sleep stages and intraday observations.
- Whether the earlier lab-machine deployment constraint remains applicable.
