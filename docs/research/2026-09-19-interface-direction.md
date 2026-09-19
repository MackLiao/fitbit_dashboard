# Fieldwork interface direction

This is implementation direction for Stage 4, not a claim that the UI exists. The approved product is a usable research workspace with three role-specific experiences. The backend and actual available data determine the controls and labels.

## Shared visual language

Use a warm paper canvas (`#f5f5f0`), near-white panels, dark green ink (`#182c29`), restrained teal (`#16665b`), and muted sage and ochre. Thin borders and generous spacing establish hierarchy; avoid turning every label into a card. Prefer a clean system sans-serif, tabular numerals for measures, and a compact mono style only for participant codes and receipts. Charts and small icons should be original code-native SVG.

A fixed-width desktop sidebar contains the Fieldwork wordmark, a short “Wearable research workspace” subtitle, current workspace selector, primary navigation, and account/sign-out controls. The main page has a small study or workspace eyebrow, a clear title, a short contextual sentence, and relevant actions. Keep a visible “Synthetic demonstration” status throughout the signed-in experience; explain live-provider limitations in the source panel and data limitations near affected charts.

Use sentence case. Status labels must contain words, not color alone. Success feedback belongs beside the completed action; error feedback should explain what the user can do next. A button must perform its named action. Do not add placeholder search, notification, settings, download, or navigation affordances.

## Research workspace

Navigation: Overview, Participants, Compare, Exports. Study and inclusive calendar-date controls persist as people move between these views. On first load, select a useful recent range within the available synthetic history, and show the full available range nearby. Do not silently change a user-selected range after a refresh.

The overview's main visual is a coverage matrix: coded participants down the left, calendar days across the top, and a metric selector for steps, heart rate, and sleep. Its legend distinguishes daily summary availability, stored raw detail, and no observation. The matrix does not imply device wear or study adherence. A compact group of factual totals above it can show visible participants, dates in range, and participants with observations. Describe the denominator. Selection opens a participant detail view; wider ranges can use explicitly labeled weekly buckets or a bounded horizontal region.

The participant list pairs codes with available dates and metric availability. Search filters codes; no email or identity data appears here. Participant detail places a daily timeline above a focused day inspector. The latter switches between step intervals, heart-rate samples and sleep sessions/stages, states its time basis, and offers dates with stored detail. Missing raw detail has an informative state instead of a broken chart. Daily-only synthetic history carries a clear provenance label.

Compare accepts an explicit small participant selection and shows aligned daily timelines plus descriptive statistics. Explain whether HR statistics average observed samples or available daily means. Do not add diagnostic interpretation, readiness scores, inferred adherence, or significance claims.

Exports combine a compact request form with durable history. Users choose included participants, measures, dates and daily versus stored-detail resolution. The request becomes a real queued job with progress/status, then an authorized download. Explain daily-only omissions before raw-detail export and in the manifest. Rejected or revoked downloads display the returned permission state.

## Patient workspace

Navigation: Overview, My data, Contribute, Participation. The overview prioritizes a clear contribution status and a small set of personal charts within an explicit date range. Use “Mean observed heart rate,” never “resting heart rate” for a sample mean. Missing values display an em dash and an explanation; recorded zero steps display zero.

Contribute has two substantive panels: Upload an archive and Automatic collection. The upload panel names the supported demonstration format, offers its sample download, accepts a real ZIP, and shows the resulting receipt/history with safe errors. The collection panel names the mock source, connection state, last/next sync where available, and real connect, sync and disconnect actions. No flow asks for nonexistent Google credentials or suggests the mock source is a connected Fitbit account.

Participation lists studies independently, with enrollment state, demonstration consent, sharing state and appropriate actions. A withdrawal confirmation states the actual consequence: that study's researcher access stops; future collection stops when no eligible, actively sharing, consented study remains. Disconnecting the source stops its collection regardless of other study enrollments. Existing records remain under the documented retention behavior, and the patient retains access to their own stored data. Consent text is explicitly for the demonstration.

## Admin workspace

Navigation: Studies, People & access, Operations. Study creation and activation controls sit with the study list. People & access combines users, study memberships and invitation history without hiding which action changes which permission. Invitation creation shows the generated acceptance link once with a copy action and an explicit expiry. Pending links can be revoked. Patient participation is created through patient invitations, not a fabricated patient membership assignment.

Operations presents job type, safe status, attempts and timestamps, with retry only when supported by the backend. Audit events show safe identifiers and action names. Admin screens do not embed health charts or treat administrative membership as a measurement grant.

## Interaction and accessibility

All controls have labels, keyboard focus and appropriate disabled/pending states. Switching study/date must cancel or ignore older responses. Session expiration returns a clear sign-in state. Accounts without an active workspace get an explanation and sign-out. Date-only values render without time-zone shifts; intraday UTC and original offsets are distinguished.

At 390 px width, collapse navigation into an accessible menu, stack panels, keep primary actions reachable, and confine unavoidable wide tables to named scroll regions. Charts retain a text summary and units. Honor reduced motion. Verify actual login, upload, source actions, research selection/export and admin invitation flows in the in-app browser at desktop and phone widths; component tests alone are not visual acceptance.

## API integration details

Use the implemented OpenAPI contract, not guessed response fields. The public
`/api/runtime` response controls demonstration and provider-availability copy;
`/api/auth/me` supplies current capabilities, the patient identifier, and the
in-memory CSRF token. A typed client must handle structured validation failures,
safe error messages, and expired sessions consistently. Use same-origin `/api`
requests through the development proxy, matching the deployed origin model.

The current invitation URL is `/accept-invitation?token=...`. Support that exact
route, keep the token only in temporary component state, remove it from the
address bar after capture, and use a no-referrer policy. Never include it in
logs, persistent browser storage, or screenshots. New and existing accounts
follow the actual acceptance response; do not assume acceptance always creates
an immediately authenticated new account.

Download exports through their authorized API route with useful handling of
revoked access. Clear prior results when a scope request fails, and cancel or
ignore responses from a previous study, participant, date range, or account.
An unavailable raw-detail date must lead to a useful availability explanation
and selectable dates; do not fabricate detail from daily-only summaries.

Meaningful frontend tests should cover role-based navigation, unauthenticated
invitation acceptance, a CSRF-protected mutation, upload receipt progression,
permission/session errors, and an older request resolving after scope changes.
Assert visible outcomes rather than component internals. Include calendar-date
formatting and the distinction between a missing value and recorded zero. The
browser walkthrough separately verifies rendering, real service integration,
keyboard use, and narrow layouts.

Use the authorized available-range endpoints to choose the initial dates; the
fixed demonstration anchor is deliberately independent of today's date. The
bulk date-coverage endpoint has a response-cell budget. Paginate participant
rows to stay within that budget, and group wide ranges into explicitly labeled
calendar-week buckets when helpful. A weekly cell must describe observed days
and stored-detail days within its actual denominator; it must not imply that
one observation establishes a complete week. Keep the user's selected date
range intact across this presentation change. Aggregate coverage counts alone
cannot establish which individual days are missing.

Parse decimal measurement values according to the actual JSON schema before
plotting or formatting them. Daily charts break at absent dates and null values;
they must not connect unrelated points across gaps. Stored zero is a plotted
value. Detail views retain UTC instants and the original offsets and explain
any server aggregation using its returned observation count and metadata.
