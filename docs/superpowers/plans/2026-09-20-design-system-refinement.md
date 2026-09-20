# Fieldwork design-system refinement implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. One fresh Terra max implementer owns this cohesive frontend stage; a fresh Astra xhigh spec review and independent quality review follow. User already selected this workflow and authorized execution.

**Goal:** Align every Fieldwork frontend surface with the contextual requirements of the user-invoked design-taste-frontend skill, preserving all data and access behavior.

**Architecture:** Retain React19/Vite, existing routes and request/session boundaries. Add one official Carbon React design foundation, local fonts, semantic light/dark themes, and shared product controls/layout. Keep existing SVG data geometry and real tables; use narrow presentation adapters instead of replacing the application model.

**Tech stack:** TypeScript, React19, Vite7, Carbon React1.116, IBM Plex, Sass, Vitest/Testing Library. Backend/native deployment changes are limited to consistent telemetry-disabled frontend installation/build policy.

Read `docs/research/2026-09-20-design-system-refinement.md` for the complete design contract and `.local/taste-audit.md` for source findings. The original `docs/research/2026-09-19-interface-direction.md` remains the functional contract. Changes are not complete until all tasks and independent gates close.

## Ownership and file map

- `frontend/package.json`, `pnpm-lock.yaml`, `pnpm-workspace.yaml`: exact compatible design/font/Sass dependencies, deterministic install, disabled telemetry scripts.
- `frontend/src/design/Theme.tsx`, `theme.scss`, `fonts.scss`: new focused theme preference/provider/control, semantic tokens and selected local fonts. Equivalent clear names are acceptable.
- `frontend/src/styles.css` (or focused `.scss` replacements), `main.tsx`: root design styles and layout, remove superseded hard-coded palette rather than stacking overrides.
- `frontend/src/components/AppShell.tsx`, new `Fieldmark.tsx`: retain brand, navigation and account functions; implement responsive shell, skip link and focus behavior.
- `frontend/src/components/State.tsx`, `DateRangeControls.tsx`, optional focused `PageHeader.tsx`/form primitives: genuine Carbon shared controls/states, consistent hierarchy and error associations.
- `frontend/src/pages/{auth,research,patient,admin}/*.tsx`: complete all existing surfaces using those controls/layout, retaining fields/order/text/handlers.
- `frontend/src/components/Charts.tsx`, `CoverageMatrix.tsx`: semantic visual tokens and accessible framing only; preserve geometry, counts and navigation.
- `frontend/src/design/Theme.test.tsx`, `components/AppShell.test.tsx`, existing range/page tests: meaningful behavior/keyboard/error relationship coverage.
- `scripts/fieldwork`, `deploy/Dockerfile.web`, native/package tests/docs: only the required frontend telemetry/build policy integration; no unrelated operations refactor. Change `scripts/runtime.py` only if its subprocess environment actually requires it.
- `docs/research/2026-09-20-design-system-refinement.md`, this plan, `docs/VALIDATION.md`: trace direction, implementation, actual evidence and remaining gates accurately.

## Task1: Install one verified design foundation

- [x] Inspect current `git status`, lockfile, installed React and runtime policy; preserve unrelated/private artifacts. Announce the actual package install command before imports.
- [x] Set `IBM_TELEMETRY_DISABLED=true` and the pnpm dependency script deny policy before any install. Keep esbuild allowed. Inspect all added dependency postinstall scripts, explicitly deny telemetry-only packages, and never run their collector.
- [x] Run from frontend with bundledNode24/pnpm11 and workspace cache/temp:

```sh
IBM_TELEMETRY_DISABLED=true pnpm add --save-exact @carbon/react@1.116.0 react-is@19.3.0 @ibm/plex-sans@1.1.0 @ibm/plex-mono@2.5.0
IBM_TELEMETRY_DISABLED=true pnpm add -D --save-exact sass@1.104.1
```

- [x] Inspect installed component typings/exports and compile an actual component import. Use supported styles/icons from the package, for example:

```tsx
import { Button, Select, SelectItem, TextInput } from '@carbon/react'
import { Menu, Close } from '@carbon/react/icons'
```

- [x] Integrate the optout in native dependency-install/build environments and before the container build's dependency install. Preserve existing command parsing, cache paths, proxy, process ownership and production guard semantics. Run the affected native/package tests.

## Task2: Build semantic themes and locally served typography

- [x] Add focused tests before new theme behavior: no stored choice follows system and its change event; Light/Dark override wins; returning to System follows current preference; blocked browser storage still renders; theme change does not remount the authenticated application or change current study/range. Use a controlled matchMedia stub, not a color snapshot.
- [x] Implement a root provider and explicit labeled System/Light/Dark control available in auth and signed-in shells. Store only the presentation choice under a dedicated key. Keep unrelated auth/API code untouched. A suitable typed preference contract is:

```ts
export type ThemePreference = 'system' | 'light' | 'dark'
export type ResolvedTheme = 'light' | 'dark'
export function resolveTheme(preference: ThemePreference, systemDark: boolean): ResolvedTheme {
  return preference === 'system' ? (systemDark ? 'dark' : 'light') : preference
}
```

- [x] Use Carbon root theme/token support and a bounded Fieldwork accent/chart extension. Define all surface/text/border/focus/status/metric/stage colors in the theme layer; remove scattered old hex values. Preserve non-color status cues and distinct stage/metric meanings.
- [x] Disable Carbon's broad default font-face generation if replacing it with chosen local assets. Define only used weights and supported files, for example after checking actual package paths:

```scss
@font-face {
  font-family: 'IBM Plex Sans';
  font-style: normal;
  font-weight: 400;
  font-display: swap;
  src: url('@ibm/plex-sans/fonts/split/woff2/IBMPlexSans-Regular-Latin1.woff2') format('woff2');
}
```

- [x] Add chosen medium/semibold and Mono faces as actually used; preserve glyph fallback. Inspect the actual package licenses and include required font redistribution notices in the shipped static build (for example under public/licenses), not only in node_modules. No remote font links. Verify emitted assets contain the intended subset, not unused global families. Run theme tests and build.

## Task3: Replace the shared shell, controls and states

- [x] Add keyboard tests for mobile menu open/Escape/focus return, route activation/close and skip-to-content. Assert hidden nav cannot receive focus. Test stable main focus after deliberate navigation, but not after data polling or a theme change.
- [x] Reuse the exact existing geometric Fieldmark on all auth/shell surfaces. Implement a responsive Carbon-based product shell with wordmark, workspace chooser, unchanged nav labels/paths, account/sign-out and theme control. Preserve source order where practical and avoid duplicated visible navigation.
- [x] Replace shared native-styled buttons/inputs/selects/checkboxes/status treatments with actual Carbon components. Keep precise handler values, disabled/pending semantics, labels and form ordering. Use type-safe adapters only when they reduce repeated field wiring; no broad any-prop bridge.
- [x] Add range error association tests: invalid From/To report their shared error ID and aria-invalid, invalid drafts do not trigger onValidRange, correcting the range restores the existing callback semantics. Use unique IDs for multiple range instances. Carbon TextInput can retain native `type="date"`; do not replace it with a new date parsing/timezone library.
- [x] Standardize small page headers, section headings, static loading/empty/error/status surfaces and action alignment. Preserve actual safe error messages and all existing retries. Remove purely redundant decorative labels and pulsing-dot decoration. Keep loading announcements.
- [x] Run the shared shell/range and existing App/auth/session tests before broad page conversion. If behavior fails, investigate the exact component event/focus semantics, not the data logic.

## Task4: Apply the design coherently to every role and auth route

- [x] Auth: Login and Invitation use the same type, mark, inputs, errors and theme. Preserve temporary invite token capture/removal, existing/new account continuation, form fields/order and every cookie-operation barrier.
- [x] Research: Overview, Participants/detail, Compare and Exports retain study/date context, codes, selections, coverage interpretation, queues and downloads. Improve scope toolbar, matrix framing, detail inspector, selection region and export form/history hierarchy. No invented totals or behavior.
- [x] Patient: Overview, My data, Contribute and Participation use clearer contribution status, personal trends, distinct upload/mock collection tasks and readable consent/withdrawal sections. Preserve consent copy and own-data access explanations.
- [x] Admin: Studies, People & access, Operations group existing forms and real records without nested-card clutter. Preserve every privileged-action label, scope and field order. This stage does not execute privileged live test mutations.
- [x] Keep every existing table's headers and named scroll region. Recolor/retype SVG charts and coverage indicators from semantic tokens, preserving geometry, missing/zero/unknown, full UTC/original-offset labels, chart summaries and stage durations. Preserve functional em dashes and mathematical symbols under the approved data contract.
- [x] Apply flexible inner grids and an earlier shell collapse. Verify intrinsic minima, long words/codes and controls at390/721/768/900/1024px and desktop; do not hide important columns or controls just to fit. Keep page-level horizontal overflow absent and genuine wide-table scrolling intentional. The initial browser walkthrough retained named table scroll regions, but the independent specification review later identified the export form issue and main reproduced it overflowing at900px. The bounded inline-size reflow's focused browser recheck then measured900px page/options at885/885px and511/511px client/scroll widths, and1024px at1009/1009px and625/625px, with the form composed in one column.

## Task5: Verify the candidate and inspect the real UI

- [x] Run `pnpm test`, `pnpm typecheck`, `pnpm build`, `pnpm install --lockfile-only --frozen-lockfile --ignore-scripts`, and `git diff --check` with workspace temp/cache and telemetry disabled. Preserve existing coverage; do not weaken tests to accept lost behavior.
- [x] Rerun20 original independent probes through the existing configs under `frontend/.local/stage4-quality` and `frontend/.local/spec-quality-rereview` (paths and commands in `.local/stage4-quality-approved-8e1ff9d.md`). The unchanged originals were reproduced as 15/20: five selector assertions conflict only with Carbon TextInput's permanent empty counter alert. Their source and JSON reports remain untouched. Ignored Stage6 compatibility copies select only Fieldwork's named, message-bearing `cds--inline-notification` alerts and retain every original session/cookie/body assertion; those 20 adapted cases pass. See the implementation record below.
- [x] Report compiled JS/CSS/font sizes and gzip alongside `.local/stage6-asset-baseline.json`. Trim genuinely unused component styles/fonts where practical. Do not invent Lighthouse or performance results.
- [x] Give main a stable candidate and service status before browser work. Main owns browser automation using the approved in-app skill, and checks all role surfaces, themes, keyboard behavior, contrast, chart labels, responsive/zoom layouts and actual asset/timing information. Standalone Playwright/CDP/other browser mechanisms are prohibited.
- [x] Fix observed visual/interaction defects, rerun affected tests and build, and have main recheck changed surfaces. The missing Carbon layout-token defect was corrected and the real browser recheck confirmed 32px theme control, 40px inputs/visibility toggle, and 48px submit sizing.

## Task6: Independent gates and integrated delivery

- [x] Fresh Astra xhigh specification review verifies the complete design/preservation scope and actual implementation. Same Terra implementer closes findings, same reviewer rechecks.
- [x] Fresh independent Astra xhigh quality review examines maintainability, accessibility, theme/build integration and regressions. Close material findings and recheck.
- [x] Record exact gate commits and verification, including unexecuted Lighthouse/container/lab/live-provider checks. Do not claim final root integration has occurred yet.
- [x] Complete fresh integrated review, safe local root fast-forward, fresh seed/runtime and actual browser/HTTP acceptance. Code `481aa190` approved; root gate 169 backend/81 frontend. No remote deployment or push.

## Runtime and review constraints

One shipping implementer at a time. Main and reviewers do not make concurrent
implementation edits. Use the existing worktree `build/fresh-platform`; do not
create another checkout or mutate root. All temp/cache/DB artifacts stay under the
workspace volume because the system volume is nearly full. Use bundled Node24,
pnpm11, Python3.11 and native PostgreSQL 14 only where narrow operation tests need it.
No Docker installation or service management outside owned instances.

The two optional BROWSER-QA access changes rejected by automatic review are never
retried through browser, API, CLI or another agent. They are granting
researcher@example.test BROWSER-QA membership and revoking its pending
browser-revoked@example.test invitation. Existing isolated automated tests provide
boundary evidence. Main coordinates all browser actions and any owned service
restart. Do not touch historical benchmark records/private files or source/restored
recovery artifacts. Preserve mock-only integration and real Takeout limitations.

## Stage 6 implementation record

The implementation uses `@carbon/react@1.116.0`, `react-is@19.3.0`,
`@ibm/plex-sans@1.1.0`, `@ibm/plex-mono@2.5.0`, and `sass@1.104.1` at exact
versions where the plan requires them. The installation was announced before
imports, used bundled Node 24 and pnpm 11 with workspace cache/temp paths,
`IBM_TELEMETRY_DISABLED=true`, and `--ignore-scripts`. The inspected
`@carbon/react` postinstall is `ibmtelemetry --config=telemetry.yml`; it was not
run. The resolved `@carbon/icons-react` postinstall is explicitly denied as well.
`frontend/pnpm-workspace.yaml` denies every discovered Carbon/Plex
telemetry-bearing build script and retains `esbuild: true`. The native launcher
and web Docker build export the same opt-out before dependency operations.

The shipped Sass entrypoint imports Carbon's reset, themes, required selected
components, and its supported `layout` module. The latter is necessary to emit
the root layout custom properties used by Carbon controls. A real-browser report
found that omission in the first candidate; the corrected build includes, for
example, `--cds-layout-size-height-lg: 3rem`, rather than compensating with
product-specific pixel overrides. Local Plex Latin-1 Sans regular/medium/semibold
and Mono regular/medium assets are declared with `font-display: swap`; the IBM
Plex OFL notice is shipped at `frontend/public/licenses/IBM-Plex-OFL-1.1.txt`.

`ThemeProvider` supplies System, Light and Dark preferences through Carbon root
themes, while semantic Fieldwork tokens cover product accent, charts, coverage,
status, focus and readable foreground pairs. The application now uses shared
Carbon controls and states throughout auth, patient, research and administrative
surfaces. The shell has keyboard-tested menu dismissal/focus return and skip-link
behavior, an earlier responsive collapse, and dynamic viewport fallbacks for the
shell, auth surface and mobile menu. Repeated generic workspace eyebrows were
removed; access, invitation, local-auth and study-code context remains visible.
Chart geometry, detail mode, missing/zero rendering, timestamps, legal/consent
copy, form order, routes, and session/API behavior were not changed.

The original independent probe source files remain unchanged. Their first Stage 6
reproduction yielded 15 passing and five failing cases: quality 5/6, body-race
2/3, spec 1/2, flow 4/4, logout-overlap 2/2, and current-401 1/3. Each failure
is the same component semantic change: Carbon `TextInput` always mounts an empty
`span.cds--text-input__counter-alert[role=alert]`, so former unqualified alert
count, uniqueness or absence assertions see a second, non-application alert.
The reports are retained as `frontend/.local/stage6-original-probe-*.json`.
Ignored copies under `frontend/.local/stage6-probe-adapters` only replace those
unqualified selectors with helpers that require a message-bearing Fieldwork
`cds--inline-notification[role=alert]` and the original safe message or explicit
absence of application error. All cookie, session, request-generation, retry and
body-race assertions remain intact. The adapter configuration passes 20/20 cases.

Initial verification included focused native telemetry/package policy tests 16/16,
focused Theme/AppShell/Login/App tests 23/23, a 20-file/66-test frontend run,
adapter probes 20/20, TypeScript build/typecheck, production build, frozen-lockfile
and diff checks. The independent specification review later reproduced the
Contribute receipt test race and identified the 900px export overflow, which main
then reproduced in the controlled browser. The post-correction candidate passes a
fresh 21-file/72-test frontend run, the 11-case focused
Login/Invitation/Contribute regression, the 3-case isolated specification probe,
all 20 adapted session/invitation probes, the affected native package-policy test,
typecheck, production build and warm frozen-lockfile policy verification. Main's
focused browser recheck is recorded in `.local/stage6-browser-evidence.md`;
the subsequent same-reviewer closure is recorded below.


## Review closure

Both reviews approve `cadb114`. Independent quality checks at that exact commit:
72 frontend tests, 20 adapted critical probes, four specification closure probes,
typecheck, production build, frozen-lock policy verification, the affected package
policy test and diff check. See Validation and review-log for cache provenance,
original probe limitations, actual browser attribution and all closed findings.
Final integrated review approves code `481aa190`. Main-checkout bootstrap, full native gate (169 backend/81 frontend), fresh seed, four-role HTTP and controlled-browser acceptance passed; see HANDOFF and VALIDATION.
