# Fieldwork handoff

Fieldwork is a fresh research dashboard with a React interface, FastAPI API,
PostgreSQL database, private data storage, and a separate durable worker. No
legacy application code or database was migrated. The local build uses synthetic
data, as agreed when Google integration credentials were unavailable.

**Local delivery verified:** the complete application, requested Carbon frontend
refinement, tests, and lab deployment package are integrated into the main project
folder. Independent integrated review approves code `481aa190`; the final root gate
passes **169 backend and 81 frontend tests**, lint, typecheck and production build.
Fresh database, four-role HTTP and actual browser acceptance passed. Two earlier
native backup/restore rehearsals are also verified. This is a synthetic local
application; the real-provider and lab-deployment limits below remain explicit.

**October 4 Google integration update:** the root checkout now includes the opt-in
connection, encrypted grants, study consent and sync implementation. Verification:
359 backend tests, 84 frontend tests and the production build passed. See
[the current validation record](VALIDATION.md#october-4-2026--google-application-integration).
The running native demonstration was not migrated or restarted; its earlier
runtime and the new opt-in source code are distinct. Live in-app OAuth and lab
container deployment remain to be verified.

## Open the local demonstration

The native launcher defaults to [http://127.0.0.1:5180](http://127.0.0.1:5180),
with its API at `127.0.0.1:8010` and a dedicated PostgreSQL cluster on port `56441`.
These are loopback addresses on the machine running the application.

On this host, the private, non-secret `.local/host-environment.sh` selects the
verified Node24, pnpm11, Python3.11, uv and PostgreSQL14 binaries. From the project
root, use:

```sh
source .local/host-environment.sh
./scripts/fieldwork status
./scripts/fieldwork start
./scripts/fieldwork stop
```

The API, worker, web server and dedicated PostgreSQL cluster were left running
from this main checkout at handoff. `start` resumes the prepared installation
without reseeding. For a new installation, `./scripts/fieldwork dev` explicitly
bootstraps locked dependencies, migrations and the synthetic seed before starting.
See [Operations](OPERATIONS.md) for prerequisites, binary overrides, private state,
backup/restore commands and the separate lab package. The older worktree/manual
services were stopped; their databases, benchmarks and recovery evidence remain
preserved under `.worktrees/fresh-build/.local` and its backend private directories.

All accounts below use **`fieldwork-demo-only`**. These are public, local demo
credentials; production mode rejects demonstration seeding.

| Workspace | Email | Useful first action |
| --- | --- | --- |
| Researcher | `researcher@example.test` | Explore study `DEMO`, choose `P-DEMO-001`, and open a detailed measurement. |
| Patient | `patient@example.test` | View personal charts, upload the supplied synthetic sample, or connect the mock source. |
| Administrator | `admin@example.test` | Inspect studies, invitation workflows, operations, and audit history. |
| Secondary researcher | `researcher-secondary@example.test` | Inspect the separate study fixture; the primary study's health records are inaccessible. |

An administrator role alone does not grant access to participant health data.
Researcher access requires current study membership and an eligible, consenting,
actively sharing participant enrollment. Researchers see participant codes.
Patients can still read their own data after withdrawing from a study.

## What is included

- Carbon controls, locally served IBM Plex typography, System/Light/Dark themes,
  responsive role navigation, keyboard focus behavior and associated field errors.
- Invitation-only accounts, secure sessions, role-specific workspaces, multiple
  studies, study-scoped permissions, and local one-time invitation links.
- Patient charts, a synthetic ZIP sample/upload flow, durable import receipts,
  explicit mock-source connection/disconnection, and scheduled mock collection
  while that source is connected and collection remains authorized.
- Research participant search, date and cohort filters, coverage, daily trends,
  available intraday steps/heart rate, sleep sessions and stages, and queued CSV ZIP
  exports with manifests and recorded dataset revisions.
- Private raw and normalized files, retained source candidates, duplicate handling,
  explicit gaps and zero values, source provenance, and original UTC offsets.
- Native operation scripts and a lab package using PostgreSQL, a separate API and
  worker, and a static frontend behind a same-origin Caddy HTTPS proxy.

The backend, database, authorization, upload processing, worker, query, and export
flows run locally. The external provider and demonstration measurements are
synthetic. Invitations are delivered as local links; no email service is configured.

## Demonstration data

The primary `DEMO` study contains 100 coded participants plus a separate secondary
study fixture with one participant. The primary daily history covers
**March 9, 2023 through March 8, 2026**: 1,096 days and 327,243 current daily summary
rows across steps, heart rate, and sleep. Missing measurements are intentional.

Detailed observations are limited to the first five primary participants for
March 2–8, 2026: 6,510 step/heart-rate observations, 35 sleep sessions, and 140
stages. The three-year history is synthetic daily summaries, not three years of
native-resolution device records. The supplied upload sample uses March 9, 2026,
so it can be exercised without overlapping the seeded detailed window.

For `P-DEMO-001` on March 8, the expected daily and detailed **asleep** values are
both 360 minutes. The synthetic sleep session includes awake stages, so its total
duration is different. See [the data contract](data-contract.md) for exact field,
time, missing-data, archive, and reconciliation rules.

## Verification and launch limits

[Validation](VALIDATION.md) records executed checks, review commits, browser
walkthroughs, measured scale results, and recovery evidence. [The review
log](review-log.md) records the staged independent reviews. Historical benchmark
artifacts are preserved separately from the fresh operational/final demonstration;
they are not a claim that historical rows were rewritten after later fixes.

Google application OAuth, encrypted refresh grants, personal-account linking,
versioned study consent, background sync and patient controls are now implemented
as an opt-in integration. The existing native demo remains disconnected from real
Google data. See [Google setup](GOOGLE_HEALTH_SETUP.md#application-connection-implemented-opt-in)
for configuration, the application callback, test evidence and remaining live
verification. Real Google Takeout archives remain unsupported; uploads still accept
only the documented synthetic fixture in nonproduction demo mode.

The lab deployment package has static validation only on this host. Container
build/run, PostgreSQL 16 container recovery, a public HTTPS deployment, and live
provider validation have not been executed. Native PostgreSQL 14 rehearsal results
are recorded separately. Nothing has been pushed, published, or deployed remotely.

Before real participant use, the lab needs its institutional consent/withdrawal
and retention rules, a reviewed real-data collection integration, operational
credential and backup management, and an actual lab deployment validation. The
demo consent record is explicitly nonproduction. This build makes no clinical or
regulatory certification claim. See [Security](SECURITY.md) and
[Operations](OPERATIONS.md) for the implemented boundaries and remaining work.

Automatic approval review rejected two optional browser QA changes: granting
`researcher@example.test` access to the temporary `BROWSER-QA` study, and revoking
that study's pending `browser-revoked@example.test` invitation. The review cited
missing explicit authorization for those exact privileged access changes. Neither
action was executed or retried through another interface. Those browser checks and
expanded withdrawal browser checks remain unexecuted; isolated automated
authorization tests provide the corresponding boundary evidence.
