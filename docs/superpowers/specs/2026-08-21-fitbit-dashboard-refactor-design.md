# Fitbit Research Dashboard Refactor — Requirements Canvas

> **How to contribute:** The two researchers add ideas, research value, and priority. The sole developer checks technical constraints and turns approved items into the build backlog. Add comments directly beneath the relevant prompt. Do **not** enter passwords, API keys, tokens, or participant data.

## 1. Goal and Stage 1 scope

We are replacing the legacy Fitbit research dashboard. The research workflow remains useful, but Fitbit's APIs, authorization model, and data schema have changed.

- **Stage 1 includes:** a local database and backend on the lab machine, new patient/researcher/admin interfaces, current Fitbit integration, and role-based access control.
- **Stage 1 excludes:** cloud hosting/storage, a cloud-budget commitment, and legacy features that are not prioritized.
- **Success:** a ranked Stage 1 backlog, identified access/data dependencies, and a clear owner or open question for each decision.

**Priority:** **P0** = launch blocker; **P1** = high value soon after launch; **P2** = useful with a workaround; **Future** = later, including cloud migration.

---

## 2. Legacy workflow: keep, change, or retire

For each important workflow, report, or export from the old dashboard, add:

- **Workflow/report:**
  - **Who uses it and why:**
  - **Keep, change, or retire:**
  - **Current pain point / desired improvement:**
  - **Priority:** P0 / P1 / P2 / Future

Consider: Which outputs are essential for active studies or publications? What requires manual spreadsheets or developer help? Which historical data must remain available?

---

## 3. Fitbit data and integration needs

Describe the research need rather than a specific endpoint. The developer will map approved needs to the current Fitbit API and schema.

- **Research question or workflow:**
  - **Data or measure needed:**
  - **Granularity and time range:**
  - **Refresh cadence:**
  - **Historical backfill needed:** Yes / no / unsure
  - **Data-quality concern:**
  - **Priority:** P0 / P1 / P2 / Future

Decisions to make:

- Which participant actions are needed: connect, reconnect, reauthorize, revoke access, or change data-sharing preferences?
- Which records need raw Fitbit data, normalized records, derived metrics, or more than one?
- What should happen when data are delayed, incomplete, unavailable, or the schema changes?

---

## 4. Role-based access control

- **Patient:** manage their own account, participation, Fitbit connection, and data-sharing preferences; see their own appropriate status.
- **Researcher:** access approved data, dashboards, and authorized exports for assigned studies only.
- **Admin:** manage users, study membership, role assignments, configuration, and audit records.

For each additional permission, add:

- **Action and role:**
  - **Data scope:** Own participant / assigned study / all studies
  - **Why it is needed:**
  - **Approval or audit required:**
  - **Priority:** P0 / P1 / P2 / Future

Key decisions: Who approves study membership? Can researchers see identifiers or contact participants? Which actions must be audited? What happens when a researcher leaves or a participant withdraws?

---

## 5. Features to prioritize

For each proposed feature, add:

- **Feature:**
  - **Target role:**
  - **Research value / decision enabled:**
  - **Required data:**
  - **Acceptance criteria:** How we know it works
  - **Priority and stage:** P0/P1/P2/Future; Stage 1/Future

Ideas to consider: enrollment and connection status; data completeness/non-wear/sync monitoring; cohort dashboards and timelines; search/filter/export; derived measures; account and study management; audit trail; data-quality review and support workflows.

---

## 6. Access dependencies

List access gaps without sharing secrets. Use the institution's approved access process.

- **System or dataset:**
  - **Purpose and minimum access needed:**
  - **Current owner/approver:**
  - **Status:** Unknown / requested / granted / blocked
  - **Next action and target date:**

Review access to: Fitbit developer/app configuration, the legacy dashboard/data store, and the lab machine's local backup/recovery process.

---

## 7. Local-first implementation and future cloud path

### Stage 1 guardrails

- The database and backend run on a named lab machine owner’s system.
- Access follows least privilege with a documented account lifecycle.
- Document backups, one recovery test, updates, monitoring, and the incident contact.
- Record access changes, exports, and other security-relevant actions.

### Future cloud migration

Keep these as **Future** until the professor and lab leadership assess budget and institutional options: hosting/managed database, storage/backups, identity and MFA, monitoring, and operational support.

---

## 8. Approved backlog and review

The developer records each decision as:

- **ID and requirement:**
  - **Roles affected:**
  - **Priority and stage:**
  - **Dependencies:**
  - **Status:** Proposed / approved / deferred / blocked
  - **Target review date:**

Suggested flow:

1. Researchers add and prioritize ideas for one week.
2. Developer groups duplicates and identifies technical dependencies.
3. Review P0/P1 items, RBAC boundaries, and access owners together.
4. Developer converts approved Stage 1 items into the implementation plan and validates them against the current Fitbit API/schema.
