# Browser acceptance route

This is the planned walkthrough, not execution evidence. Record actual results
and screenshots in the final validation report. Use the in-app browser against
the running local web app and API; component tests complement this walkthrough.

## Primary demonstration

1. Sign in as the documented researcher. Check the synthetic-data notice,
   study selector, available calendar range, and recent coverage matrix. Change
   measure and date range, search a participant code, and open a detail view.
2. Inspect daily trends and a day with stored step, heart-rate, and sleep detail.
   Check a daily-only day and a missing day. Confirm their explanations differ,
   recorded zero remains visible, chart units are clear, and sleep can cross
   midnight without shifting its assigned local date.
3. Compare a small selected cohort. Confirm selection and date controls remain
   coherent across navigation, and HR weighting is explained.
4. Request a daily export and a stored-detail export. Observe durable status,
   then download through the authorized application route. Separately inspect
   the actual ZIPs, inventory, CSVs, and manifest digests using local tools.
5. Sign out, then sign in as the documented patient. Inspect personal charts,
   download the synthetic archive, upload it, and observe the worker receipt.
   Upload it again and verify duplicate handling. Confirm imported dates are
   discoverable even when outside the default chart window.
6. Connect the mock collection source, observe its first job, request a sync,
   and disconnect. Check state and actionable errors. Confirm no screen claims
   a connected live Fitbit account or requests unavailable credentials.
7. Pause and restore sharing for the primary demonstration patient, leaving
   the original sharing state restored at the end. Verify source scheduling
   recovery in backend tests; do not wait a full scheduled interval in the UI.

## Invitation, consent, and withdrawal

Use a separate browser-verification study and synthetic account for irreversible
withdrawal so the primary 100-participant demonstration remains usable.

1. As admin, create the verification study and a patient invitation. Inspect the
   one-time acceptance link, copy it, sign out, and accept through the actual
   invitation page with a new synthetic password. Do not publish invitation
   tokens in screenshots or documentation.
2. Confirm the account begins with pending consent and disabled sharing. Grant
   the explicitly labeled demonstration consent and enable sharing. Upload the
   sample and verify real data appears. Exercise an invalid upload and inspect
   its safe, useful feedback.
3. Withdraw this verification participation. Confirm researcher access and
   future collection stop, while the patient can still view retained own data.
   Backend tests cover completed-export denial and authorization races.
4. As admin, create and revoke a second pending invite and inspect operations
   and audit screens. Verify that admin navigation does not offer measurements
   merely because the user administers the study.

## Responsive and error checks

- Inspect desktop and 390-pixel layouts with screenshots. Confirm the menu is
  operable, forms fit, tables scroll within their labeled containers, and
  primary actions remain reachable.
- Exercise keyboard navigation and visible focus, accessible control labels,
  chart text summaries, loading/empty/error states, and disabled pending actions.
- Check a failed login and an invalid invitation. Exercise session/permission
  failure behavior through meaningful component and API tests, plus the browser
  where practical. Health data from a previous account or scope must not remain
  displayed after a rejected request or sign-out.
- Inspect browser errors and API logs for unexplained failures. Reset temporary
  viewport overrides and leave the final deliverable at a useful overview.

Record any extra verification accounts/studies separately from the primary seed
counts. Describe unexecuted checks explicitly rather than implying a standalone
Playwright suite was run.
