# Fieldwork frontend design refinement

The user explicitly requested a frontend refactor using
`/Users/mackliao/.codex/skills/taste-skill/SKILL.md` after the initial implementation.
This supplements the approved interface direction and preserves its functional
contract. It is a design stage before final integrated review and local handoff.

Reading this as: a research dashboard for patients, researchers, and lab
administrators, with a calm, precise visual language, leaning toward Carbon's
official React system. `DESIGN_VARIANCE: 3`, `MOTION_INTENSITY: 2`,
`VISUAL_DENSITY: 5` (research tables may be denser where useful).

The skill explicitly excludes dashboards and directs this context to systems such
as Carbon. Apply its audit-first, preservation, typography, contrast, real-component,
theme, responsiveness, and verification principles. Marketing heroes, photography,
marquees, novelty animation, invented data, and aggressive copy truncation do not
belong in this application. No new approval is necessary: this refactor is explicitly
authorized, and protected identity, routes, forms, and consent content are preserved.

## Audit and visual direction

The source audit is `.local/taste-audit.md`. Current visual debt includes 144 distinct
hard-coded colors, no dark theme, small-label contrast concerns requiring rendered measurements, 55px page
titles beside 11px working text, repeated uppercase labels, uniform nested cards,
inconsistent status treatments, and tablet layouts wider than their available space.
Rendered checks determine actual contrast findings: the sign-in note measured5.169:1 despite an earlier source-only4.18 estimate. Typography and tablet overflow are confirmed baseline problems.
Main then confirmed the tablet problem in the real browser at head2b2711b:
768x900 viewport,753px client width,912px document scroll width,244px persistent
sidebar and a cramped date explanation. Baseline screenshots and measurements are
in `.local/stage6-browser-evidence.md`; they are not post-refactor acceptance.

Use Carbon's productive type/spacing/control system and actual React components.
Keep the Fieldwork name, exact geometric mark, and recognizable teal identity.
Use a restrained light canvas with clear work sections and a dark equivalent with
the same hierarchy. Prefer one quiet page header, an integrated scope toolbar,
clearly separated sections, and rows/dividers over another nested card. Make the
data and actions the visual focus. Retire redundant decorative eyebrows while
retaining meaningful study/workspace context and all explanatory data limitations.

Use locally served IBM Plex Sans and Mono with font-display swap. Body/working text
is normally14-16px, compact metadata at least12px, section headings20-24px, and page
headings28-36px. Participant codes, receipts, and numeric columns use tabular figures;
mono is reserved for identifiers. Avoid global tiny text and oversized titles.

Use Carbon semantic colors plus a small, documented set of brand and chart tokens.
Light and dark themes follow system preference by default, with an explicit
System/Light/Dark control available on signed-in and auth surfaces. Only that
non-sensitive presentation preference may be persisted; never store auth/health
data in browser storage. Change the entire page theme coherently, including native
controls, chart labels, borders, focus, menus, status tags, and empty/error states.
Keep one brand action color; necessary metric, sleep-stage, danger, warning and
success colors retain semantic roles and labels/patterns. Primary and secondary
text/control boundaries and chart marks need measured contrast in both themes.

Use official Carbon Button, text/password inputs, Select, Checkbox/radio, Tag,
notifications and suitable navigation primitives. Native semantic tables and real
SVG data charts remain appropriate. Do not add a new table engine or chart library
for existing bounded static tables. Do not import Carbon and then restyle almost
every component into the old system. Use supported theme tokens and narrow layout
composition. New interface icons come from Carbon's own icon exports; the existing
brand mark and data geometry are preserved.

## Responsive and accessible composition

Keep the wordmark visible on mobile. A responsive sidebar/header or disclosure must
have keyboard-operable controls, Escape dismissal with sensible focus return, no
hidden tabbable navigation, and a skip-to-content path. Move focus appropriately
after deliberate SPA navigation without disrupting polling, theme changes or typing.
Keep all existing route slugs, navigation labels, workspace behavior and sign-out.

At390px, stack form fields and work sections and keep actions usable. At721,768,900,
1024px avoid the current combined fixed sidebar/form minimum-width pressure.
Use a shell collapse threshold and flexible inner grids based on usable width.
Keep wide real tables/matrices inside labeled keyboard-scrollable regions; the page
itself must not overflow horizontally. Test200% zoom/large text and long study names,
codes/emails. Maintain minimum24px target sizes and preferably44px for primary
touch controls, without turning every data cell into a huge card.

Associate field errors with their controls (unique IDs, aria-invalid/describedby or
the official equivalent). Keep visible labels above controls, field names/order,
date types and valid-range commit behavior. Differentiate pending from unavailable;
disabled actions must not all imply a running request. Retain visible status words,
safe error text, retries and state boundaries. Use static or reduced-motion-aware
loading skeletons/statuses without decorative perpetual animation or major layout
shift. Focus/hover/press feedback is enough at motion2.

Research: coverage remains the overview's central work area; scope/legend/denominators
are easy to scan. Participant selection, raw-detail inspector, compare and exports
retain genuine controls and complete availability/provenance copy. Improve selection
regions and form spacing without adding search/bulk-selection workflow features.
Patient: contribution status and personal charts remain prominent; upload and mock
collection are distinct tasks; participation/withdrawal consequences stay legible.
Admin: distinguish invitation, staff membership, user/history and operations sections;
keep permission scope visible and all existing form ordering/labels. Auth pages use
the same Fieldmark, fonts, controls and theme without an unrelated marketing layout.

## Preserved behavior and explicit contextual exceptions

Do not change API/session/request-generation logic, consent or retention copy,
role access, study/date persistence, invitation token handling, job polling/download
guards, missing/zero distinctions, chart gaps/time geometry, UTC/original offsets,
or descriptive-statistic denominators. The approved missing-value em dash and
mathematical minus/range symbols remain functional notation; the skill's marketing
punctuation ban must not mechanically replace these or legal text. Do not imply
unknown values were never recorded. Other purely decorative prose can use plain
punctuation, but rewriting data/legal semantics is out of scope.

Live Google OAuth/linking/token storage/transport/sync are still unimplemented;
controlled v4 mapping and mock integration only. Real Takeout remains unsupported.
Do not make UI copy or docs imply that entering credentials completes integration.

## Dependencies and build constraints

Primary verification on2026-09-20UTC:
- https://carbondesignsystem.com/developing/frameworks/react/ documents actual
  components, styles, icons and Vite support in `@carbon/react`.
- npm registry latest metadata: `@carbon/react@1.116.0` accepts React/ReactDOM19,
  `react-is@19`, and Sass^1.33. Current compatible published versions read were
  `react-is@19.3.0`, `sass@1.104.1`, `@ibm/plex-sans@1.1.0`,
  `@ibm/plex-mono@2.5.0`. Confirm package contents/lock consistency on install.
- https://carbondesignsystem.com/elements/themes/code/ documents root themes and
  extension tokens; a separate themes package is unnecessary with Carbon React.
- https://github.com/ibm-telemetry/telemetry-js documents
  `IBM_TELEMETRY_DISABLED=true`. Set this before initial install and persist it in
  all native/container build/install entrypoints. pnpm must explicitly disallow
  telemetry-only dependency scripts, preserving the existing esbuild permission.

Executed install from frontend used bundledNode24/pnpm11, workspace cache/temp,
and `--ignore-scripts` after the commands were announced:
`IBM_TELEMETRY_DISABLED=true pnpm add --save-exact @carbon/react@1.116.0 react-is@19.3.0 @ibm/plex-sans@1.1.0 @ibm/plex-mono@2.5.0 --ignore-scripts`
and `IBM_TELEMETRY_DISABLED=true pnpm add -D --save-exact sass@1.104.1 --ignore-scripts`.
The installed `@carbon/react` postinstall was inspected as
`ibmtelemetry --config=telemetry.yml` and was not run. The explicit pnpm policy
denies every discovered Carbon/Plex telemetry-bearing package script and retains
the existing `esbuild` allowance. `scripts/fieldwork` and `deploy/Dockerfile.web`
also set the opt-out before frontend dependency operations. Never enable telemetry.
Do not separately add Carbon icons/styles/themes if its supported exports suffice.
Avoid full multilingual font output where a locally served Latin subset suffices;
keep legitimate fallback glyphs and font licenses. Inspect compiled assets and
tree-shaking; use component-level Sass imports if the full sheet adds unused bulk.

The existing production build at84f87a2 is about333KiB JS and23KiB CSS uncompressed.
Exact read-only baseline is `.local/stage6-asset-baseline.json`. Public tarball
inspection confirmed per-family local split assets such as
`@ibm/plex-sans/fonts/split/woff2/IBMPlexSans-Regular-Latin1.woff2` and corresponding
Mono files. Inspect actual installed package exports before referencing them.
Carbon styles already depends on Plex families, so declaring the two direct font
dependencies enables supported direct references without duplicate version trees.
Record actual before/after JS/CSS/font sizes, including gzip, and explain the
component-library cost. No artificial benchmark claims. No new analytics, remote
fonts, runtime CDN, marketing imagery, or additional animation framework.

## Implemented candidate and browser recheck

The candidate adds a root `ThemeProvider` with System/Light/Dark selection and
Carbon `white`/`g100` roots. Fieldwork owns only a small semantic extension for
its teal action, charts, sleep stages, coverage, status and focus colors. The
dark primary action uses `#0f766e` with Carbon's white text-on-color, a measured
source pair of 5.473:1. Coverage cells have explicit on-accent foreground tokens;
raw count metadata is at least 12px. Chart tick/date labels are 15px in the
360-unit SVG viewBox so their rendered size remains usable at narrow containers;
the existing 600px detail-mode condition and all chart geometry remain unchanged.

Selected local IBM Plex Sans regular/medium/semibold and Mono regular/medium
Latin-1 files use `font-display: swap`, with the redistributed OFL notice at
`frontend/public/licenses/IBM-Plex-OFL-1.1.txt`. Carbon component Sass is selected
rather than importing the broad bundle. The entrypoint also imports Carbon's
supported `layout` Sass module, which emits the layout custom properties required
by real Carbon control heights. This was corrected after the first browser pass
reported collapsed controls from absent layout tokens; the rebuilt sheet emits
`--cds-layout-size-height-lg: 3rem`.

Auth, patient, research and administrative routes use the shared mark, theme,
Carbon controls and status surfaces while retaining form order, route/nav labels,
safe errors, retries, consent/retention copy, sessions and data semantics.
The responsive shell exposes a keyboard-tested menu and skip link. It uses dynamic
viewport fallbacks for the shell, auth layout and scrollable mobile navigation.
Generic repeated workspace eyebrows were retired while access, invitation,
local-auth and study-code context remains visible.

The unchanged original independent probes were deliberately reproduced. Fifteen
of 20 passed; the five failures are only former unqualified `role=alert` assertions
now also seeing Carbon TextInput's permanently mounted empty counter announcement.
The original files and JSON reproduction reports are preserved. Ignored Stage6
compatibility copies target only the application’s message-bearing Carbon inline
notification alert, retain every session/cookie/body-race assertion, and pass all
20 cases. This is test-harness compatibility evidence, not a change to session or
alert runtime behavior.

The corrected layout-token candidate passed its initial production build,
typecheck, full frontend regression, frozen-lockfile and diff checks, focused
native telemetry/package tests, and the 20 adapted probe cases. Main then recorded
a real-browser walkthrough across auth and all role pages using a light/dark
walkthrough and representative 390/721/768/900/1024 widths, keyboard paths,
charts, scroll regions and selected contrast pairs. This was not an exhaustive
route-by-theme matrix. Its evidence is `.local/stage6-browser-evidence.md`; that
report preserves the limits of the available browser capability.

The subsequent independent specification review identified a 900px export form
overflow and precise auth-field, selected-file, telemetry-policy and test-stability
corrections; main reproduced the layout defect in the controlled browser. The
revised candidate uses an inline-size export reflow, accessible associations only
for known password/credential failures,
visible archive-name feedback, an explicit Carbon icon telemetry denial and a
fresh-query receipt assertion. Main's focused post-correction browser recheck
measured the 900px page/export options at 885/885px and 511/511px client/scroll
widths, and the 1024px counterparts at 1009/1009px and 625/625px; both used the
one-column usable-width form composition. It confirmed login's 401 field
association and retained form-level incomplete-invitation behavior. Invitation
401/422 and selected-file feedback are isolated-test evidence, not live invitation
or file-picker checks. Independent gates remain pending; this document does not
treat root integration or unexecuted Lighthouse/zoom/OS-emulation checks as
complete.

The post-correction frontend regression passes 21 files and 72 tests, alongside
typecheck, production build, warm frozen-lockfile policy verification, the affected
native package-policy test, the isolated specification probe and all 20 adapted
independent session/invitation probes. The reviewer’s earlier first 65/66 frontend
result is retained as the stale-receipt assertion finding; it is not reported as a
passing run.

## Acceptance

Complete all roles/auth routes and loading/error/empty/disabled states, not just
the initial overview. Run existing frontend tests/typecheck/build/frozen-lock checks
and20 preserved independent session/invitation probes. Add meaningful tests for
theme system/override behavior, menu Escape/focus, and field-error associations;
do not write brittle color snapshots or implementation-mirroring tests. Run narrow
native/container package tests if changing their telemetry build environment.

Main will use the approved in-app browser for real desktop/tablet/phone checks in
light/dark, keyboard navigation, charts and performance/contrast measurements.
No standalone Playwright/CDP/browser launch is permitted. Use Lighthouse only if a
supported browser capability exists; otherwise explicitly report it unexecuted
and provide actual available timing/layout/asset evidence without inventing a score.
Do not retry the auto-review-rejected BROWSER-QA researcher membership grant or
pending invitation revocation through any surface. No live privileged QA changes
are necessary for this design stage; isolated automated tests remain allowed.

Fresh Terra max implementation, then fresh Astra xhigh specification review,
corrections/re-review, fresh Astra xhigh quality review, corrections/re-review.
After this stage, perform the planned fresh integrated review, safe root local
fast-forward, fresh runtime/seed acceptance and final handoff. No remote publish.
